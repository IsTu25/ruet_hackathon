"""Hand-built events and FactContexts for Person B's tests (no HTTP, no sessions)."""

from datetime import datetime, timedelta
from typing import Any

from app.models import FactContext, StoredEvent
from app.timeutil import DHAKA

T0 = datetime(2026, 12, 10, 22, 30, 0, tzinfo=DHAKA)
CUSTOMER = {"id": "C-1", "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000,
            "home_geo": "Rajshahi", "account_age_days": 1460, "last_active_days": 1}


def ev(seq: int, type: str, at: int = 0, **fields: Any) -> StoredEvent:
    """Event `at` seconds after T0. Defaults: customer C-1, account A-1 on money events."""
    ts = T0 + timedelta(seconds=at)
    body: dict[str, Any] = {"seq": seq, "type": type, "ts": ts.isoformat(), "customer": CUSTOMER}
    if type in {"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY", "SALARY_CREDIT", "REMITTANCE_IN"}:
        body["account_id"] = "A-1"
    body.update(fields)
    body = {k: v for k, v in body.items() if v is not ...}  # `field=...` deletes a default
    return StoredEvent(seq, type, ts, body)


def ctx(event: StoredEvent, *history: StoredEvent, balance: int | None = None,
        fraud: frozenset[str] = frozenset()) -> FactContext:
    return FactContext(event, tuple(history), balance, fraud)


def minutes(m: int) -> int:
    return m * 60
