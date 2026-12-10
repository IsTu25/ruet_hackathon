"""Compiler under Gemini load (python-reviewer findings H1, H2, H3, M1, M2 on branch sbh)."""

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
            raise GeminiError("HTTP 429")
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


async def test_slow_batch_leaves_budget_for_per_rule_fallback(monkeypatch):
    """H1: a batch that uses its whole timeout must not starve the per-rule retries."""
    monkeypatch.setattr(module, "COMPILE_TIMEOUT_S", 0.5)
    result = await GeminiRuleCompiler(Client()).compile(ruleset(1, 2))
    assert [r.id for r in result.rules] == ["R-1", "R-2"]


async def test_per_rule_fallback_limits_concurrent_gemini_calls():
    """H2: retries after a failed batch must not fan out without bound (429 storms)."""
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
