"""Per-night state and the in-memory registry (Person A).

All mutation of a Session happens inside its sequencer's single drain task (one event at a time).
"""

from collections.abc import Mapping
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


class SessionRegistry:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def add(self, session: Session) -> None:
        self._sessions[session.session_id] = session
