"""§10.2 pipeline through the HTTP API (Person A). Person B's rule engine is replaced by a fake
that is driven by the event's memo, so these tests do not depend on B's modules."""

import copy

import pytest

from app import pipeline, service
from app.constants import DECISION_SEVERITY
from app.models import MISSING, EvalResult
from tests.fixtures.night0_rules import FakeCompiler
from tests.test_validation import CUSTOMER, VALID

TS = "2026-12-10T23:{:02d}:00+06:00"


@pytest.fixture(autouse=True)
def fake_engine(monkeypatch):
    """memo "HOLD" / "DECLINE" / "DECLINE_FREEZE" / anything else -> APPROVE."""
    def make_lookup(ctx):
        seen = {"memo": ctx.event.body.get("memo"), "balance": ctx.available_balance}
        return lambda name: seen.get(name, MISSING)

    def evaluate(ruleset, lookup):
        memo = lookup("memo") or ""
        if memo.startswith("DECLINE"):
            return EvalResult("DECLINE", ("MULE_ACTIVITY",), ("R-D",), memo.endswith("FREEZE"))
        if memo == "HOLD":
            return EvalResult("HOLD", ("ACCOUNT_TAKEOVER",), ("R-H",), False)
        return EvalResult(ruleset.default_decision, (ruleset.default_reason,), (), False)

    monkeypatch.setattr(pipeline, "make_lookup", make_lookup)
    monkeypatch.setattr(pipeline, "evaluate", evaluate)
    monkeypatch.setattr(pipeline, "facts_read", lambda ruleset: ("balance",))
    monkeypatch.setattr(service, "compiler", FakeCompiler())
    assert DECISION_SEVERITY  # keep import used


class Night:
    def __init__(self, client, sid: str, cap: int = 5, balances=None):
        self.client, self.sid, self.seq = client, sid, 0
        self.cap = cap
        self.balances = balances or {"A-1": 80000, "A-2": 1000}

    async def send(self, kind: str, **fields) -> tuple[int, dict]:
        self.seq += 1
        minute = min(self.seq, 59)
        body = {"session_id": self.sid, "seq": self.seq, "type": kind,
                "ts": TS.format(minute), "received_at": TS.format(minute), **fields}
        resp = await self.client.post("/decide", json=body)
        return resp.status_code, resp.json()

    async def start(self):
        cfg = copy.deepcopy(VALID["SESSION_START"]["config"])
        cfg["hold_capacity_per_hour"] = self.cap
        cfg["accounts"] = [{"account_id": a, "customer_id": "C-" + a, "balance": b}
                           for a, b in self.balances.items()]
        return await self.send("SESSION_START", config=cfg)

    async def transfer(self, amount: int, memo: str = "", account="A-1", rail="NPSB", to="X-9"):
        return await self.send("TRANSFER", customer=CUSTOMER, account_id=account, amount=amount,
                               rail=rail, device_id="D-1", geo="Dhaka", memo=memo,
                               counterparty={"account_id": to, "bank": "B", "name": "N",
                                             "first_seen": None})

    async def salary(self, amount: int, account="A-1"):
        return await self.send("SALARY_CREDIT", customer=CUSTOMER, account_id=account,
                               amount=amount, source="ACME")

    async def verdict(self, ref: int, verdict: str):
        return await self.send("ANALYST_VERDICT", ref_seq=ref, verdict=verdict)


@pytest.fixture
def night(client, request):
    return Night(client, "T-" + request.node.name)


ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


async def test_session_start_and_non_money_events_are_acked(night):
    assert await night.start() == (200, ACK)
    status, body = await night.send("SIM_SWAP", customer=CUSTOMER)
    assert (status, body) == (200, ACK)


async def test_unknown_session_is_400(client):
    resp = await client.post("/decide", json={
        "session_id": "nope", "seq": 2, "type": "SIM_SWAP", "ts": TS.format(1),
        "received_at": TS.format(1), "customer": CUSTOMER})
    assert (resp.status_code, resp.json()) == (400, {"error": "UNKNOWN_SESSION"})


async def test_unknown_account_is_400(night):
    await night.start()
    assert await night.transfer(10, account="A-9") == (400, {"error": "UNKNOWN_ACCOUNT"})


async def test_approved_transfer_debits(night):
    await night.start()
    status, body = await night.transfer(15000)
    assert status == 200
    assert (body["decision"], body["reason_codes"], body["matched_rules"], body["actions"],
            body["balance_after"]) == ("APPROVE", ["NONE"], [], [], 65000)
    assert body["facts"] == {"balance": 80000} and body["explanation"]


async def test_money_in_credits_and_skips_rules(night):
    await night.start()
    status, body = await night.salary(5000)
    assert (body["decision"], body["reason_codes"], body["balance_after"]) == ("APPROVE", ["NONE"], 85000)
    assert "facts" not in body and body["matched_rules"] == []


async def test_insufficient_funds_declines_without_rules(night):
    await night.start()
    _, body = await night.transfer(80001)
    assert (body["decision"], body["reason_codes"], body["matched_rules"], body["balance_after"]) == \
        ("DECLINE", ["INSUFFICIENT_FUNDS"], [], 80000)


async def test_hold_reserves_and_fraud_verdict_releases(night):
    await night.start()
    _, held = await night.transfer(15000, memo="HOLD")
    assert (held["decision"], held["reason_codes"], held["matched_rules"], held["balance_after"]) == \
        ("HOLD", ["ACCOUNT_TAKEOVER"], ["R-H"], 65000)
    assert await night.verdict(2, "FRAUD") == (200, ACK)
    _, after = await night.transfer(1)
    assert after["balance_after"] == 79999


async def test_legit_verdict_on_internal_hold_credits_receiver(night):
    await night.start()
    await night.transfer(500, memo="HOLD", rail="INTERNAL", to="A-2")
    await night.verdict(2, "LEGIT")
    _, body = await night.transfer(1, account="A-2")
    assert body["balance_after"] == 1499          # 1000 + 500 - 1


async def test_approved_internal_transfer_credits_receiver_now(night):
    await night.start()
    await night.transfer(300, rail="INTERNAL", to="A-2")
    _, body = await night.transfer(1, account="A-2")
    assert body["balance_after"] == 1299


async def test_hold_over_capacity_becomes_approve(client):
    night = Night(client, "T-cap", cap=1)
    await night.start()
    await night.transfer(100, memo="HOLD")
    _, body = await night.transfer(100, memo="HOLD")
    assert (body["decision"], body["reason_codes"], body["matched_rules"], body["balance_after"]) == \
        ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["R-H"], 79800)


async def test_decline_with_freeze_freezes_account(night):
    await night.start()
    _, body = await night.transfer(100, memo="DECLINE_FREEZE")
    assert body["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert body["balance_after"] == 80000
    _, frozen = await night.transfer(1)
    assert (frozen["decision"], frozen["reason_codes"], frozen["matched_rules"]) == \
        ("DECLINE", ["ACCOUNT_FROZEN"], [])
    _, credit = await night.salary(10)
    assert credit["decision"] == "APPROVE" and credit["balance_after"] == 80010


async def test_decline_without_freeze_has_no_action(night):
    await night.start()
    _, body = await night.transfer(100, memo="DECLINE")
    assert body["actions"] == [] and body["decision"] == "DECLINE"


async def test_rules_update_is_always_acked_even_if_nothing_compiles(night):
    await night.start()
    rules = {"version": "R-9", "default": {"decision": "HOLD", "reason": "NONE"},
             "rules": [{"id": "X", "priority": 1, "enabled": True, "text": "gibberish"}]}
    assert await night.send("RULES_UPDATE", rules=rules) == (200, ACK)
    _, body = await night.transfer(10)
    assert body["decision"] == "HOLD"             # new default adopted


async def test_compiler_crash_still_acks_and_uses_default(night, monkeypatch):
    class Broken:
        async def compile(self, raw):
            raise RuntimeError("down")
    monkeypatch.setattr(service, "compiler", Broken())
    assert await night.start() == (200, ACK)
    _, body = await night.transfer(10)
    assert body["decision"] == "APPROVE"


async def test_duplicate_money_event_is_not_applied_twice(night):
    await night.start()
    night.seq -= 0
    first = await night.transfer(100)
    night.seq -= 1
    again = await night.transfer(100)
    assert first == again and first[1]["balance_after"] == 79900
