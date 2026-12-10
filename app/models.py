"""Frozen contract: the data shapes Person A and Person B exchange.

Change only after telling the other person (see docs/WORKFLOW.md).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class _Missing:
    """Sentinel for a fact that is absent or null. Never equal to anything."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING: Any = _Missing()


@dataclass(frozen=True)
class StoredEvent:
    """A valid event that was processed, in the night's history."""

    seq: int
    type: str
    ts: datetime
    body: Mapping[str, Any]  # the raw JSON payload, never mutated


@dataclass(frozen=True)
class CompiledRule:
    id: str
    priority: int
    enabled: bool
    when: Mapping[str, Any]  # condition tree: {"fact","op","value"} | {"all"} | {"any"} | {"not"}
    decision: str            # APPROVE | HOLD | DECLINE
    reason: str              # fraud family or NONE
    freeze: bool
    stop: bool


@dataclass(frozen=True)
class CompiledRuleset:
    version: str
    default_decision: str
    default_reason: str
    rules: tuple[CompiledRule, ...] = ()

    def active_rules(self) -> tuple[CompiledRule, ...]:
        """Enabled rules in evaluation order: priority, then id by code point."""
        return tuple(sorted((r for r in self.rules if r.enabled), key=lambda r: (r.priority, r.id)))

    @staticmethod
    def without_rules(raw_ruleset: Mapping[str, Any]) -> "CompiledRuleset":
        """What a night runs on after a failed SESSION_START compile: only the default."""
        default = raw_ruleset.get("default") or {}
        return CompiledRuleset(
            version=str(raw_ruleset.get("version", "")),
            default_decision=default.get("decision", "APPROVE"),
            default_reason=default.get("reason", "NONE"),
        )


@dataclass(frozen=True)
class EvalResult:
    decision: str
    reason_codes: tuple[str, ...]
    matched_rules: tuple[str, ...]
    freeze: bool  # True if final decision is DECLINE and a matched DECLINE rule freezes


@dataclass(frozen=True)
class FactContext:
    """Everything Person B needs to compute facts and features for one event."""

    event: StoredEvent
    history: Sequence[StoredEvent]          # processed events BEFORE this one, seq order
    available_balance: int | None           # account.balance before this event (money-out only)
    confirmed_fraud_payees: frozenset[str] = field(default_factory=frozenset)
