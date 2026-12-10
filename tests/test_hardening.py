"""Review fixes (python-reviewer + external review): timeouts, failure fallbacks, isolation,
holds on one account, and a ~30-request concurrent burst across nights."""

import asyncio
import random

import pytest

from app import pipeline, service
from app.errors import ApiError
from app.validation import validate_event
from tests.test_pipeline import ACK, Night, fake_engine, night  # noqa: F401  (fixtures)
from tests.test_validation import event, without


async def test_hanging_compiler_is_cut_off_and_night_continues(night, monkeypatch):
    class Hanging:
        async def compile(self, raw):
            await asyncio.sleep(30)
    monkeypatch.setattr(service, "compiler", Hanging())
    monkeypatch.setattr(pipeline, "COMPILE_DEADLINE_S", 0.05)
    start = asyncio.get_running_loop().time()
    assert await night.start() == (200, ACK)
    assert asyncio.get_running_loop().time() - start < 1
    _, body = await night.transfer(10)
    assert body["decision"] == "APPROVE"          # default of the new ruleset


async def test_compiler_raising_cancelled_error_does_not_stall_waiting_events(night, monkeypatch):
    await night.start()

    class Cancelling:
        async def compile(self, raw):
            raise asyncio.CancelledError()
    monkeypatch.setattr(night_session(night), "compiler", Cancelling())
    rules = {"version": "R-9", "default": {"decision": "HOLD", "reason": "NONE"}, "rules": []}
    update = asyncio.create_task(night.send("RULES_UPDATE", rules=rules))
    await asyncio.sleep(0)
    status, body = await asyncio.wait_for(night.transfer(10), timeout=2)
    assert await update == (200, ACK)
    assert (status, body["decision"]) == (200, "HOLD")


def night_session(night):
    return service.registry.get(night.sid)


async def test_rule_engine_crash_falls_back_to_default_and_applies_money(night, monkeypatch):
    def broken(ruleset, lookup):
        raise RuntimeError("bug in evaluator")
    await night.start()
    monkeypatch.setattr(pipeline, "evaluate", broken)
    status, body = await night.transfer(100)
    assert status == 200
    assert (body["decision"], body["reason_codes"], body["matched_rules"], body["balance_after"],
            body["facts"]) == ("APPROVE", ["NONE"], [], 79900, {})


async def test_deeply_nested_json_is_malformed_not_500(client):
    raw = b"[" * 200_000 + b"]" * 200_000
    resp = await client.post("/decide", content=raw)
    assert (resp.status_code, resp.json()) == (400, {"error": "MALFORMED_JSON"})


def test_unknown_type_wins_over_other_envelope_problems():
    payload = without(event("LOGIN"), "ts")
    payload["type"] = "WIRE"
    with pytest.raises(ApiError) as err:
        validate_event(payload)
    assert err.value.code == "UNKNOWN_TYPE"


async def test_new_session_must_start_at_seq_1(client):
    payload = event("SESSION_START")
    payload["seq"] = 2                     # VALID["SESSION_START"] carries its own seq 1
    payload["session_id"] = "T-seq2"
    resp = await client.post("/decide", json=payload)
    assert (resp.status_code, resp.json()) == (400, {"error": "INVALID_FIELD"})


async def test_nights_with_same_accounts_are_isolated(client):
    a, b = Night(client, "T-iso-a", cap=1), Night(client, "T-iso-b", cap=1)
    await a.start()
    await b.start()
    await a.transfer(100, memo="DECLINE_FREEZE")
    _, held_a = await a.transfer(1)
    _, ok_b = await b.transfer(100, memo="HOLD")             # b's capacity untouched by a
    assert held_a["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert (ok_b["decision"], ok_b["balance_after"]) == ("HOLD", 79900)


async def test_two_holds_then_withdrawal_use_available_balance(night):
    await night.start()
    _, h1 = await night.transfer(30000, memo="HOLD")
    _, h2 = await night.transfer(30000, memo="HOLD")
    _, w = await night.transfer(25000)
    assert (h1["balance_after"], h2["balance_after"]) == (50000, 20000)
    assert (w["decision"], w["reason_codes"]) == ("DECLINE", ["INSUFFICIENT_FUNDS"])


async def test_burst_of_30_out_of_order_requests_across_3_nights(client):
    nights = [Night(client, f"T-burst-{i}") for i in range(3)]
    for n in nights:
        await n.start()
    payloads = []
    for n in nights:
        for k in range(10):
            seq = k + 2
            payloads.append({"session_id": n.sid, "seq": seq, "type": "TRANSFER",
                             "ts": f"2026-12-10T23:{seq:02d}:00+06:00",
                             "received_at": f"2026-12-10T23:{seq:02d}:00+06:00",
                             "customer": event("LOGIN")["customer"], "account_id": "A-1",
                             "amount": 1000, "rail": "NPSB", "device_id": "D", "geo": "Dhaka",
                             "counterparty": {"account_id": "X", "bank": "B", "name": "N",
                                              "first_seen": None}})
    random.Random(7).shuffle(payloads)
    start = asyncio.get_running_loop().time()
    resps = await asyncio.gather(*(client.post("/decide", json=p) for p in payloads))
    assert asyncio.get_running_loop().time() - start < 8
    by_night: dict[str, list[tuple[int, int]]] = {}
    for p, r in zip(payloads, resps, strict=True):
        assert r.status_code == 200
        by_night.setdefault(p["session_id"], []).append((p["seq"], r.json()["balance_after"]))
    for results in by_night.values():
        assert sorted(results) == [(s, 80000 - 1000 * (s - 1)) for s in range(2, 12)]
