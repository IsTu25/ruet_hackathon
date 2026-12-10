"""Request orchestration (Person A): parse → validate → sequence → pipeline."""

import json

from app.constants import MALFORMED_JSON
from app.errors import ApiError
from app.session import SessionRegistry

registry = SessionRegistry()


async def decide(raw: bytes) -> tuple[int, dict]:
    """Answer one /decide call with (HTTP status, JSON body)."""
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return 400, {"error": MALFORMED_JSON}
    if not isinstance(payload, dict):
        return 400, {"error": MALFORMED_JSON}
    try:
        return await _decide(payload)
    except ApiError as err:
        return err.status, err.body()


async def _decide(payload: dict) -> tuple[int, dict]:
    # TODO(A):
    # 1. validation.validate_event(payload)                          -> 400s
    # 2. SESSION_START: registry.create(...); else registry.get(...)  -> UNKNOWN_SESSION
    # 3. validation.validate_accounts(payload, session)              -> UNKNOWN_ACCOUNT
    # 4. return await session.sequencer.submit(payload, handler=pipeline.process)
    raise NotImplementedError("service._decide")
