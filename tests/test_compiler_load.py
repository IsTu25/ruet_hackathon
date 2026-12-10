"""Compiler under Gemini load (python-reviewer findings H2, H3, M1, M2 on branch sbh).

H1 (cap the batch at 60% of the budget) was tried and rejected: live Night 0 replays dropped both
rules because gemini-2.5-flash needs 3-4 s for the batch and per-rule calls are no faster."""

import asyncio
import gc
import json

import app.compiler.compiler as module
from app.compiler.compiler import GeminiRuleCompiler
from app.compiler.gemini import GeminiClient, GeminiError


def rule(n: int) -> dict:
    text = f"If the amount is {1000 + n} Taka or more, hold it as mule activity, and keep checking the rest."
    return {"id": f"R-{n}", "priority": n, "enabled": True, "text": text}


def when(n: int) -> dict:
    return {"fact": "event.amount", "op": "gte", "value": 1000 + n}


def ruleset(*ns: int) -> dict:
    return {"version": "v", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": [rule(n) for n in ns]}


def answer_for(user: str) -> str:
    items = json.loads(user[user.index("["):])
    return json.dumps([{"id": i["id"], "when": when(int(i["id"][2:]))} for i in items])


class Client:
    """Batch calls (more than one rule) hang until their timeout; single-rule calls answer quickly."""

    def __init__(self, batch_hangs: bool = True, batch_fails: bool = False, delay: float = 0.01) -> None:
        self.batch_hangs, self.batch_fails, self.delay = batch_hangs, batch_fails, delay
        self.calls, self.active, self.peak = 0, 0, 0

    async def generate_json(self, system: str, user: str, timeout_s: float) -> str:
        self.calls += 1
        batch = user.count('"id"') > 1
        if batch and self.batch_fails:
            return "not json"   # an unusable answer: the per-rule fallback is the right move
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if batch and self.batch_hangs:
                await asyncio.sleep(timeout_s)
                raise GeminiError("deadline reached")
            await asyncio.sleep(self.delay)
            return answer_for(user)
        finally:
            self.active -= 1


async def test_per_rule_fallback_limits_concurrent_gemini_calls():
    """H2: per-rule retries after an unusable batch answer must not fan out without bound."""
    client = Client(batch_hangs=False, batch_fails=True, delay=0.02)
    result = await GeminiRuleCompiler(client).compile(ruleset(*range(1, 9)))
    assert len(result.rules) == 8
    assert client.peak <= 3


async def test_concurrent_compiles_of_same_ruleset_share_gemini_calls():
    """H3: two nights compiling the same rules at once make one Gemini call, not two."""
    client = Client(batch_hangs=False, delay=0.05)
    compiler = GeminiRuleCompiler(client)
    first, second = await asyncio.gather(compiler.compile(ruleset(1, 2)), compiler.compile(ruleset(1, 2)))
    assert len(first.rules) == len(second.rules) == 2
    assert client.calls == 1


async def test_malformed_default_keeps_the_rules():
    """M1: an unhashable default decision must not throw every rule away."""
    raw = ruleset(1)
    raw["default"] = {"decision": ["HOLD"], "reason": {"x": 1}}
    result = await GeminiRuleCompiler(Client(batch_hangs=False)).compile(raw)
    assert [r.id for r in result.rules] == ["R-1"]
    assert (result.default_decision, result.default_reason) == ("APPROVE", "NONE")


async def test_hedged_failures_leave_no_unretrieved_task_exceptions(monkeypatch):
    """M2: a model that fails after another already answered must not log 'exception never retrieved'."""
    loop = asyncio.get_running_loop()
    seen: list[dict] = []
    old = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, ctx: seen.append(ctx))
    client = GeminiClient(api_key="k", models=("a", "b"))

    async def call(model, body, headers, deadline):
        await asyncio.sleep(0.01)
        if model == "a":
            raise GeminiError("a: HTTP 503")
        return "{}"

    monkeypatch.setattr(client, "_call", call)
    try:
        # both finish in the same wait round: one answer, one failure that must still be retrieved
        monkeypatch.setattr("app.compiler.gemini._HEDGE_AFTER_S", 0.0)
        assert await client.generate_json("s", "u", 1.0) == "{}"
        await asyncio.sleep(0.05)
        gc.collect()
        await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(old)
    assert not [c for c in seen if "never retrieved" in str(c.get("message", ""))]


# --- quota saver: an API error (429/503/transport) is not a translation problem -------------------
async def test_api_error_on_batch_retries_the_batch_once_not_every_rule():
    client = Client(batch_hangs=False, batch_fails=True)
    client_single_fails = GeminiError("HTTP 429")

    async def always_fails(system, user, timeout_s):
        client.calls += 1
        raise client_single_fails

    client.generate_json = always_fails  # type: ignore[method-assign]
    result = await GeminiRuleCompiler(client).compile(ruleset(1, 2, 3, 4, 5))
    assert result.rules == ()
    assert client.calls == 2              # one batch + one batch retry, not 1 + 5 per-rule calls


async def test_batch_retry_after_api_error_compiles_every_rule():
    client = Client(batch_hangs=False)
    answers = [GeminiError("HTTP 503")]

    async def flaky(system, user, timeout_s):
        client.calls += 1
        if answers:
            raise answers.pop()
        return answer_for(user)

    client.generate_json = flaky  # type: ignore[method-assign]
    result = await GeminiRuleCompiler(client).compile(ruleset(1, 2, 3))
    assert [r.id for r in result.rules] == ["R-1", "R-2", "R-3"]
    assert client.calls == 2


async def test_no_second_batch_when_the_budget_is_spent(monkeypatch):
    monkeypatch.setattr(module, "COMPILE_TIMEOUT_S", 0.3)
    client = Client(batch_hangs=False)

    async def slow_fail(system, user, timeout_s):
        client.calls += 1
        await asyncio.sleep(0.25)
        raise GeminiError("deadline reached")

    client.generate_json = slow_fail  # type: ignore[method-assign]
    await GeminiRuleCompiler(client).compile(ruleset(1, 2))
    assert client.calls == 1


async def test_bad_key_is_not_retried():
    from app.compiler.gemini import _Fatal

    client = Client(batch_hangs=False)

    async def forbidden(system, user, timeout_s):
        client.calls += 1
        raise _Fatal("HTTP 403")

    client.generate_json = forbidden  # type: ignore[method-assign]
    await GeminiRuleCompiler(client).compile(ruleset(1, 2))
    assert client.calls == 1


async def test_batch_calls_from_many_nights_are_limited_too():
    client = Client(batch_hangs=False, delay=0.05)
    compiler = GeminiRuleCompiler(client)
    await asyncio.gather(*(compiler.compile(ruleset(n)) for n in range(1, 9)))   # 8 nights, 8 distinct rules
    assert client.calls == 8 and client.peak <= 3
