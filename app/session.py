"""Per-night state and the in-memory registry (Person A).

All mutation of a Session happens inside its sequencer's lock (one event at a time per night).
"""

import asyncio
from dataclasses import dataclass, field
from typing import Any

from app.ledger import Ledger
from app.models import CompiledRuleset, StoredEvent


@dataclass
class Session:
    session_id: str
    config: dict[str, Any]
    ledger: Ledger
    ruleset: CompiledRuleset
    history: list[StoredEvent] = field(default_factory=list)       # processed events, seq order
    responses: dict[int, tuple[str, int, dict]] = field(default_factory=dict)  # seq -> (payload_key, status, body)
    confirmed_fraud_payees: set[str] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # TODO(A): sequencer state (next_seq, buffer, given_up, gap timer) lives in app/sequencer.py


class SessionRegistry:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def add(self, session: Session) -> None:
        self._sessions[session.session_id] = session
