"""§10.2 decision pipeline (Person A). Calls Person B only through the contract:
make_lookup(ctx), evaluate(ruleset, lookup), facts_read(ruleset), to_json(value).

Called by the sequencer for each valid, new, in-order event of a night. Always appends the
event to history after deciding it (features only ever see earlier events).
"""

import asyncio
import logging
from typing import Any

from app.constants import (ACCOUNT_FROZEN, ANALYST_VERDICT, APPROVE, COMPILE_TIMEOUT_S, DECLINE, HOLD,
                           HOLD_CAPACITY_EXCEEDED, INSUFFICIENT_FUNDS, INTERNAL_RAIL,
                           MONEY_IN_TYPES, MONEY_OUT_TYPES, NONE_REASON, RULES_UPDATE,
                           SESSION_START, TRANSFER, ack_body)
from app.evaluator import evaluate, facts_read
from app.facts import make_lookup, to_json
from app.models import CompiledRuleset, EvalResult, FactContext, StoredEvent
from app.session import Session
from app.timeutil import parse_ts

log = logging.getLogger("night_watch.pipeline")
Response = tuple[int, dict]
COMPILE_DEADLINE_S = COMPILE_TIMEOUT_S + 0.5   # hard stop even if the compiler ignores its own cap


async def process(session: Session, payload: dict[str, Any]) -> Response:
    """Process one in-order, valid, new event; append it to history; return (status, body)."""
    ts = parse_ts(payload["ts"])
    if ts is None:                               # unreachable: validation rejected bad timestamps
        raise ValueError(f"invalid ts on seq {payload['seq']}")
    event = StoredEvent(payload["seq"], payload["type"], ts, payload)
    try:
        if event.type in MONEY_IN_TYPES:
            return 200, _money_in(session, event)
        if event.type in MONEY_OUT_TYPES:
            return 200, _money_out(session, event)
        if event.type in (SESSION_START, RULES_UPDATE):
            raw = payload["config"]["rules"] if event.type == SESSION_START else payload["rules"]
            session.ruleset = await _compile(session, raw)
        elif event.type == ANALYST_VERDICT:
            _verdict(session, payload)
        return 200, ack_body()
    finally:
        session.history.append(event)


# --- rulesets -----------------------------------------------------------------

async def _compile(session: Session, raw: dict[str, Any]) -> CompiledRuleset:
    """Never fails (plan v4 #21): on any compiler error or timeout, adopt the new default only."""
    try:
        return await asyncio.wait_for(session.compiler.compile(raw), COMPILE_DEADLINE_S)
    except asyncio.CancelledError:
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise                                   # we are really being cancelled: propagate
        log.exception("compiler raised CancelledError for ruleset %s; using its default only",
                      raw.get("version"))
        return CompiledRuleset.without_rules(raw)
    except Exception:
        log.exception("compiler failed for ruleset %s; using its default only", raw.get("version"))
        return CompiledRuleset.without_rules(raw)


# --- verdicts -----------------------------------------------------------------

def _verdict(session: Session, payload: dict[str, Any]) -> None:
    ref = session.money_events.get(payload["ref_seq"])
    if ref is None:
        return                                   # never processed, given up, future, not money
    ref_payload, decision = ref
    if decision == HOLD:
        session.ledger.resolve(payload["ref_seq"], payload["verdict"])
    if payload["verdict"] == "FRAUD" and ref_payload["type"] == TRANSFER:
        session.confirmed_fraud_payees.add(ref_payload["counterparty"]["account_id"])


# --- money --------------------------------------------------------------------

def _money_in(session: Session, event: StoredEvent) -> dict:
    account, amount = event.body["account_id"], event.body["amount"]
    session.ledger.credit(account, amount)
    session.money_events[event.seq] = (event.body, APPROVE)
    return _body(APPROVE, [NONE_REASON], [], [], session.ledger.balance(account),
                 None, f"APPROVE: {amount} Taka credited to {account}; money in skips the rules.")


def _money_out(session: Session, event: StoredEvent) -> dict:
    ledger, body = session.ledger, event.body
    account, amount = body["account_id"], body["amount"]

    if ledger.is_frozen(account):
        return _store(session, event, _body(DECLINE, [ACCOUNT_FROZEN], [], [], ledger.balance(account),
                                            None, f"DECLINE: account {account} is frozen."))
    if not ledger.can_afford(account, amount):
        return _store(session, event, _body(
            DECLINE, [INSUFFICIENT_FUNDS], [], [], ledger.balance(account), None,
            f"DECLINE: available balance {ledger.balance(account)} is lower than {amount}."))

    result, facts = _run_rules(session, event, ledger.balance(account))
    decision, reasons, matched = result.decision, list(result.reason_codes), list(result.matched_rules)
    if decision == HOLD and not ledger.take_capacity(event.ts):
        decision, reasons = APPROVE, [HOLD_CAPACITY_EXCEEDED]

    actions: list[dict] = []
    if decision == DECLINE and result.freeze:
        actions = [{"type": "FREEZE", "account_id": account}]
        ledger.freeze(account)

    internal_to = body["counterparty"]["account_id"] \
        if event.type == TRANSFER and body["rail"] == INTERNAL_RAIL else None
    if decision == APPROVE:
        ledger.debit(account, amount)
        if internal_to is not None:
            ledger.credit(internal_to, amount)
    elif decision == HOLD:
        ledger.reserve(event.seq, account, amount, internal_to)

    explanation = _explain(decision, matched, reasons, facts)
    return _store(session, event, _body(decision, reasons, matched, actions,
                                        ledger.balance(account), facts, explanation))


def _run_rules(session: Session, event: StoredEvent, balance: int) -> tuple[EvalResult, dict]:
    """Step 4. A crash in the rule engine must not lose the event's money effect: fall back to
    the ruleset default with no facts, so steps 5-7 still keep the ledger consistent."""
    ruleset = session.ruleset
    try:
        ctx = FactContext(event=event, history=tuple(session.history), available_balance=balance,
                          confirmed_fraud_payees=frozenset(session.confirmed_fraud_payees))
        lookup = make_lookup(ctx)
        result = evaluate(ruleset, lookup)
        facts = {name: to_json(lookup(name)) for name in facts_read(ruleset)}
        return result, facts
    except Exception:
        log.exception("rule engine failed on seq %s; using the ruleset default", event.seq)
        return EvalResult(ruleset.default_decision, (ruleset.default_reason,), (), False), {}


def _store(session: Session, event: StoredEvent, body: dict) -> dict:
    session.money_events[event.seq] = (event.body, body["decision"])
    return body


def _body(decision: str, reasons: list[str], matched: list[str], actions: list[dict],
          balance_after: int, facts: dict | None, explanation: str) -> dict:
    out = {"decision": decision, "reason_codes": reasons, "matched_rules": matched,
           "actions": actions, "balance_after": balance_after}
    if facts is not None:
        out["facts"] = facts
    out["explanation"] = explanation
    return out


def _fmt(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _explain(decision: str, matched: list[str], reasons: list[str], facts: dict) -> str:
    who = f"by {', '.join(matched)}" if matched else "by the default (no rule matched)"
    shown = ", ".join(f"{k}={_fmt(v)}" for k, v in facts.items())
    return f"{decision} {who} ({', '.join(reasons)}); facts: {shown or 'none'}."
