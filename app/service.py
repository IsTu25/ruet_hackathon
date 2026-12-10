"""Request orchestration (Person A): parse → validate → session → sequencer → pipeline."""

import json
from typing import Any

from app import pipeline
from app.compiler.compiler import GeminiRuleCompiler
from app.constants import INVALID_FIELD, MALFORMED_JSON, SESSION_START, UNKNOWN_SESSION
from app.errors import ApiError
from app.ledger import Ledger
from app.models import CompiledRuleset
from app.sequencer import Sequencer
from app.session import Session, SessionRegistry
from app.validation import validate_accounts, validate_event

FIRST_SEQ = 1
MAX_BODY_BYTES = 1_000_000   # a real event or ruleset is a few KB
MAX_SEQ_AHEAD = 10_000       # a real night has a few hundred events; stops unbounded reorder buffers
PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
registry = SessionRegistry()
compiler: Any = GeminiRuleCompiler()   # RuleCompiler; tests swap it for FakeCompiler


async def decide(raw: bytes) -> tuple[int, dict]:
    """Answer one /decide call with (HTTP status, JSON body)."""
    if len(raw) > MAX_BODY_BYTES:
        return 413, {"error": PAYLOAD_TOO_LARGE}
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return 400, {"error": MALFORMED_JSON}
    if not isinstance(payload, dict):
        return 400, {"error": MALFORMED_JSON}
    try:
        return await _decide(payload)
    except ApiError as err:
        return err.status, err.body()


async def _decide(payload: dict[str, Any]) -> tuple[int, dict]:
    validate_event(payload)
    session = registry.get(payload["session_id"])
    if session is None:
        if payload["type"] != SESSION_START:
            raise ApiError(400, UNKNOWN_SESSION)
        if payload["seq"] != FIRST_SEQ:             # §6: seq 1 is always SESSION_START
            raise ApiError(400, INVALID_FIELD)
        session = _new_session(payload)
        registry.add(session)
    validate_accounts(payload, session.account_ids)
    if session.sequencer is None:                    # unreachable: set in _new_session
        raise RuntimeError("session without sequencer")
    if payload["seq"] > session.sequencer.next_seq + MAX_SEQ_AHEAD:
        raise ApiError(400, INVALID_FIELD)
    return await session.sequencer.submit(payload)


def _new_session(payload: dict[str, Any]) -> Session:
    config = payload["config"]
    balances = {a["account_id"]: a["balance"] for a in config["accounts"]}
    session = Session(
        session_id=payload["session_id"],
        account_ids=frozenset(balances),
        ledger=Ledger(available=balances, hold_capacity_per_hour=config["hold_capacity_per_hour"]),
        compiler=compiler,
        ruleset=CompiledRuleset.without_rules(config["rules"]),
    )

    async def handle(event: dict[str, Any]) -> tuple[int, dict]:
        return await pipeline.process(session, event)

    session.sequencer = Sequencer(config["gap_timeout_ms"], handler=handle)
    return session
