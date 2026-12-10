"""Balances, reservations, freezes, analyst capacity (Person A). Plan: §10.1, §10.3-10.5.

Mutated only from the night's single drain task (one event at a time), so no locking is needed.
"""

from dataclasses import dataclass, field
from datetime import datetime

from app.timeutil import dhaka_hour_key


@dataclass(frozen=True)
class OpenHold:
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

    def can_afford(self, account_id: str, amount: int) -> bool:
        return self.available[account_id] >= amount

    def credit(self, account_id: str, amount: int) -> None:
        self.available[account_id] += amount

    def debit(self, account_id: str, amount: int) -> None:
        self.available[account_id] -= amount

    def reserve(self, seq: int, account_id: str, amount: int, internal_to: str | None) -> None:
        self.available[account_id] -= amount
        self.open_holds[seq] = OpenHold(account_id, amount, internal_to)

    def take_capacity(self, ts: datetime) -> bool:
        """Use one analyst slot in the Dhaka hour of `ts`; False if that hour is full."""
        key = dhaka_hour_key(ts)
        used = self.holds_used.get(key, 0)
        if used >= self.hold_capacity_per_hour:
            return False
        self.holds_used[key] = used + 1
        return True

    def resolve(self, seq: int, verdict: str) -> bool:
        """Close the open hold `seq`: FRAUD releases, LEGIT captures. False if nothing was open."""
        hold = self.open_holds.pop(seq, None)
        if hold is None:
            return False
        if verdict == "FRAUD":
            self.credit(hold.account_id, hold.amount)
        elif hold.internal_to is not None:
            self.credit(hold.internal_to, hold.amount)
        return True

    def freeze(self, account_id: str) -> None:
        self.frozen.add(account_id)

    def is_frozen(self, account_id: str) -> bool:
        return account_id in self.frozen
