"""English ruleset -> CompiledRuleset (Person B). Plan: Compiler section + v3 #12-14 + v4 #21-24.

- outcome (decision/reason/freeze/stop) by regex on the fixed §1.7 words (outcome.py) — not the LLM
- condition by Gemini: one call per ruleset (enabled, uncached rules; cache key = rule text)
- validate (ops, value types, nesting <= MAX_NESTING) + cross-check numbers / quoted strings vs text
- invalid -> per-rule retry -> drop the rule; all within COMPILE_TIMEOUT_S
- compile() NEVER raises: always returns the new version/default/ids/priorities/enabled
- disabled rules are kept with enabled=False and an empty condition (never evaluated)
"""

import asyncio
import json
import logging
import re
import time
from functools import partial
from typing import Any

from app.compiler.gemini import GeminiClient, GeminiError, _Fatal
from app.compiler.outcome import Outcome, parse_outcome
from app.compiler.prompt import build_system_prompt, build_user_prompt
from app.compiler.seed import SEED_RULES
from app.compiler.validate import InvalidCondition, cross_check, validate_condition
from app.constants import APPROVE, COMPILE_TIMEOUT_S, NONE_REASON, RULE_DECISIONS, RULE_REASONS
from app.models import CompiledRule, CompiledRuleset

log = logging.getLogger("night_watch.compiler")
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")
BATCH_TRIES = 2  # a batch that hit an API error is sent once more, never split per rule
MAX_PARALLEL_CALLS = 3  # per-rule retries in flight at once, across all nights (free-tier rate limits)
MIN_CALL_S = 0.1
MIN_RETRY_S = 1.0  # a second batch with less time than this cannot finish: it only spends quota


class GeminiRuleCompiler:
    def __init__(self, client: GeminiClient | None = None) -> None:
        self._client = client or GeminiClient()
        # rule text -> {"when": condition}; Night 0's known texts start compiled (seed.py, Person B)
        self._cache: dict[str, dict[str, Any]] = {text: {"when": when} for text, when in SEED_RULES.items()}
        self._inflight: dict[str, asyncio.Future[None]] = {}  # rule text -> translation in progress
        self._slots = asyncio.Semaphore(MAX_PARALLEL_CALLS)
        self._system = build_system_prompt()

    async def compile(self, raw_ruleset: dict[str, Any]) -> CompiledRuleset:
        """Never raises (plan v4 #21): worst case the ruleset has no rules, only its default."""
        try:
            return await self._compile(raw_ruleset)
        except Exception:  # noqa: BLE001 - the contract is "never raises"
            log.exception("ruleset compile crashed; running on the default only")
            return CompiledRuleset.without_rules(raw_ruleset if isinstance(raw_ruleset, dict) else {})

    # -- internals -----------------------------------------------------------
    async def _compile(self, raw: dict[str, Any]) -> CompiledRuleset:
        default = raw.get("default")
        default = default if isinstance(default, dict) else {}
        decision = _pick(default.get("decision"), RULE_DECISIONS, APPROVE)
        reason = _pick(default.get("reason"), RULE_REASONS, NONE_REASON)
        entries = [e for e in (raw.get("rules") or []) if _well_formed(e)]

        outcomes: dict[str, Outcome] = {}
        pending: dict[str, str] = {}  # rule text -> id of the first rule using it
        for entry in entries:
            if not entry["enabled"]:
                continue  # disabled rules are skipped completely: no outcome, no Gemini call
            outcome = parse_outcome(entry["text"])
            if outcome is None:
                log.warning("rule %s dropped: no decision in its text", entry["id"])
                continue
            outcomes[entry["id"]] = outcome
            if entry["text"] not in self._cache:
                pending.setdefault(entry["text"], entry["id"])

        if pending:
            await self._translate_shared(pending)

        rules = []
        for entry in entries:
            if not entry["enabled"]:
                rules.append(CompiledRule(entry["id"], entry["priority"], False, {}, APPROVE,
                                          NONE_REASON, False, False))
                continue
            outcome, cached = outcomes.get(entry["id"]), self._cache.get(entry["text"])
            if outcome is None or cached is None:
                if outcome is not None:
                    log.warning("rule %s dropped: could not be compiled", entry["id"])
                continue
            rules.append(CompiledRule(entry["id"], entry["priority"], True, cached["when"],
                                      outcome.decision, outcome.reason, outcome.freeze, outcome.stop))
        return CompiledRuleset(str(raw.get("version", "")), decision, reason, tuple(rules))

    async def _translate_shared(self, pending: dict[str, str]) -> None:
        """Translate `pending`, joining any translation of the same text already running for another
        night. Waits at most COMPILE_TIMEOUT_S; an unfinished translation keeps running (bounded by its
        own timeout) and fills the cache for later rulesets."""
        waits = {self._inflight[text] for text in pending if text in self._inflight}
        mine = {text: rid for text, rid in pending.items() if text not in self._inflight}
        if mine:
            task = asyncio.ensure_future(asyncio.wait_for(self._translate(mine), COMPILE_TIMEOUT_S))
            for text in mine:
                self._inflight[text] = task
            task.add_done_callback(partial(self._finished, tuple(mine)))
            waits.add(task)
        done, _ = await asyncio.wait(waits, timeout=COMPILE_TIMEOUT_S)
        if len(done) < len(waits):
            log.warning("compile exceeded %.1fs; unfinished rules are dropped", COMPILE_TIMEOUT_S)

    def _finished(self, texts: tuple[str, ...], task: asyncio.Future[None]) -> None:
        for text in texts:
            if self._inflight.get(text) is task:
                del self._inflight[text]
        if task.cancelled():
            return
        if isinstance(task.exception(), TimeoutError):  # also marks the exception as retrieved
            log.warning("translation exceeded %.1fs", COMPILE_TIMEOUT_S)

    async def _translate(self, pending: dict[str, str]) -> None:
        """Batch call first, with the whole budget: a live run showed a single batch on gemini-2.5-flash
        can take 3-4 s and per-rule calls are no faster, so capping the batch only drops rules. Rules
        that fail get one call each with what is left, at most MAX_PARALLEL_CALLS at a time.
        An API error (429/503/transport) says nothing about the rules: the whole batch is retried once
        instead of one call per rule, which would only spend more of the free-tier quota."""
        started = time.monotonic()
        items = [{"id": rid, "text": text} for text, rid in pending.items()]
        failed = items
        for attempt in range(BATCH_TRIES):
            try:
                failed = await self._attempt(items, started, COMPILE_TIMEOUT_S)
                break
            except _Fatal as exc:  # bad key / forbidden: every retry fails the same way
                log.warning("batch compile failed, not retried: %s", exc)
                return
            except GeminiError as exc:
                log.warning("batch compile failed (attempt %d): %s", attempt + 1, exc)
                left = COMPILE_TIMEOUT_S - (time.monotonic() - started)
                if attempt + 1 == BATCH_TRIES or left < MIN_RETRY_S:
                    return
            except Exception as exc:  # noqa: BLE001 - unparseable answer: per-rule retries may still work
                log.warning("batch compile failed: %s", exc or type(exc).__name__)
                break
        if failed:
            results = await asyncio.gather(*(self._retry(i, started) for i in failed), return_exceptions=True)
            for item, result in zip(failed, results, strict=True):
                if isinstance(result, BaseException) or result:
                    log.warning("rule %s dropped after retry: %s", item["id"],
                                result if isinstance(result, BaseException) else "invalid condition")

    async def _retry(self, item: dict[str, str], started: float) -> list[dict[str, str]]:
        return await self._attempt([item], started, COMPILE_TIMEOUT_S)

    async def _attempt(self, items: list[dict[str, str]], started: float, budget: float) -> list[dict[str, str]]:
        """One Gemini call for `items`; cache what validates; return the items that did not."""
        async with self._slots:  # every Gemini call, batch or retry, from every night shares the limit
            remaining = max(MIN_CALL_S, budget - (time.monotonic() - started))
            text = await self._client.generate_json(self._system, build_user_prompt(items), remaining)
        whens = _parse_response(text, [i["id"] for i in items])
        failed = []
        for item in items:
            when = whens.get(item["id"])
            problem = _check(item["text"], when)
            if problem is None:
                self._cache[item["text"]] = {"when": validate_condition(when)}
            else:
                log.warning("rule %s rejected: %s", item["id"], problem)
                failed.append(item)
        return failed


def _pick(value: Any, allowed: frozenset[str], fallback: str) -> str:
    return value if isinstance(value, str) and value in allowed else fallback


def _well_formed(entry: Any) -> bool:
    return (isinstance(entry, dict) and isinstance(entry.get("id"), str)
            and type(entry.get("priority")) is int and isinstance(entry.get("enabled"), bool)
            and isinstance(entry.get("text"), str))


def _check(text: str, when: Any) -> str | None:
    """Problem with a candidate condition, or None when it is valid and agrees with the text."""
    if when is None:
        return "no condition returned"
    try:
        clean = validate_condition(when)
    except InvalidCondition as exc:
        return str(exc)
    return cross_check(text, clean)


def _parse_response(text: str, ids: list[str]) -> dict[str, Any]:
    """Accepts [{"id","when"}], {"id": when}, {"rules": [...]} or a bare condition for one rule."""
    data = json.loads(_FENCE.sub("", text))
    if isinstance(data, dict) and isinstance(data.get("rules"), list):
        data = data["rules"]
    if isinstance(data, list):
        out = {}
        for entry in data:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                out[entry["id"]] = entry.get("when", entry.get("condition"))
        return out
    if isinstance(data, dict):
        if isinstance(data.get("id"), str) and ("when" in data or "condition" in data):
            return {data["id"]: data.get("when", data.get("condition"))}
        if len(ids) == 1 and any(k in data for k in ("fact", "all", "any", "not")):
            return {ids[0]: data}
        return {k: (v.get("when", v) if isinstance(v, dict) and "when" in v else v) for k, v in data.items()}
    return {}
