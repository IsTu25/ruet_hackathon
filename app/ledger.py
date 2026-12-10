"""Balances, reservations, freezes, analyst capacity (Person A). Plan: §10.1–10.5."""

from dataclasses import dataclass, field


@dataclass
class OpenHold:
    seq: int
    account_id: str
    amount: int
    internal_to: str | None  # receiving A- account if INTERNAL transfer


@dataclass
class Ledger:
    available: dict[str, int]                 # account_id -> available balance
    hold_capacity_per_hour: int
    frozen: set[str] = field(default_factory=set)
    open_holds: dict[int, OpenHold] = field(default_factory=dict)  # seq -> hold
    holds_used: dict[tuple, int] = field(default_factory=dict)     # dhaka (date, hour) -> count

    def balance(self, account_id: str) -> int:
        return self.available[account_id]

    # TODO(A): credit, debit, reserve, capacity_left/use_capacity, freeze,
    #          resolve_verdict(seq, verdict) -> release / capture (+ INTERNAL credit)
