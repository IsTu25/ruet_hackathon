"""Per-night state and the in-memory registry (Person A).

All mutation of a Session happens inside its sequencer's single drain task (one event at a time).
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.ledger import Ledger
from app.models import CompiledRuleset, StoredEvent
from app.sequencer import Sequencer


@dataclass
class Session:
    session_id: str
    account_ids: frozenset[str]
    ledger: Ledger
    compiler: Any                                   # RuleCompiler
    ruleset: CompiledRuleset
    sequencer: Sequencer | None = None
    history: list[StoredEvent] = field(default_factory=list)      # processed events, seq order
    # seq -> (payload, final decision) of every processed money event
    money_events: dict[int, tuple[Mapping[str, Any], str]] = field(default_factory=dict)
    confirmed_fraud_payees: set[str] = field(default_factory=set)


SESSION_IDLE_S = 6 * 3600  # a night lasts minutes; idle nights are dropped so 48 h of grading fits in RAM


class SessionRegistry:
    def __init__(self, idle_s: float = SESSION_IDLE_S, clock: Callable[[], float] = time.monotonic) -> None:
        self._sessions: dict[str, Session] = {}
        self._last_seen: dict[str, float] = {}
        self._idle_s, self._clock = idle_s, clock

    def get(self, session_id: str) -> Session | None:
        session = self._sessions.get(session_id)
        if session is not None:
            self._last_seen[session_id] = self._clock()
        return session

    def add(self, session: Session) -> None:
        now = self._clock()
        for sid in [s for s, seen in self._last_seen.items() if now - seen > self._idle_s]:
            del self._sessions[sid], self._last_seen[sid]
        self._sessions[session.session_id] = session
        self._last_seen[session.session_id] = now
