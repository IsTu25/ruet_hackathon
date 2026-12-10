"""f.* features from the night's history (Person B). Plan: "Features" section + review fixes 5, 6.

One declarative spec per keyword; one generic engine computes them all.
Source of truth: Rule Language §2 (keyword table).
"""

import json
from dataclasses import dataclass
from typing import Any

from app.constants import (
    BILL_PAY, CARD_TXN, DEVICE_CHANGE, LOGIN, MFS_CASHOUT, PASSWORD_RESET, SIM_SWAP, TRANSFER,
)
from app.models import MISSING, FactContext, StoredEvent
from app.timeutil import in_window, whole_minutes


@dataclass(frozen=True)
class FeatureSpec:
    event_types: frozenset[str]
    key: str                       # dotted path shared with the current event, e.g. "account_id"
    window_min: int | None         # None = no window ("latest earlier event" / "mins since")
    include_current: bool          # "The current event also counts if it qualifies"
    agg: str                       # count | distinct | sum | max | latest_field | mins_since
    field: str | None = None       # value path for distinct / sum / max / latest_field
    where: tuple[tuple[str, str, Any], ...] = ()   # filters: (path, "eq"|"gte"|"lte"|"missing", v)
    empty: Any = 0                 # value when nothing counts: 0 or MISSING


def get_path(body: Any, path: str) -> Any:
    """Walk a dotted path through nested dicts. Absent or null -> MISSING; "" is present."""
    cur = body
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    return MISSING if cur is None else cur


def _fs(*types: str) -> frozenset[str]:
    return frozenset(types)


_OUT = _fs(TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)
_FAILED = (("success", "eq", False),)
_OK = (("success", "eq", True),)


def _count(types, key, window, where=(), inc=False) -> FeatureSpec:
    return FeatureSpec(types, key, window, inc, "count", None, where, 0)


def _distinct(types, key, window, field, inc=False) -> FeatureSpec:
    return FeatureSpec(types, key, window, inc, "distinct", field, (), 0)


def _sum(types, key, window, where=(), inc=False) -> FeatureSpec:
    return FeatureSpec(types, key, window, inc, "sum", "amount", where, 0)


def _max(types, key, window, inc=False) -> FeatureSpec:
    return FeatureSpec(types, key, window, inc, "max", "amount", (), MISSING)


def _latest(types, key, field) -> FeatureSpec:
    return FeatureSpec(types, key, None, False, "latest_field", field, (), MISSING)


def _since(types, key, where=()) -> FeatureSpec:
    return FeatureSpec(types, key, None, False, "mins_since", None, where, MISSING)


FEATURE_SPECS: dict[str, FeatureSpec] = {
    "f.agents_90m": _distinct(_fs(MFS_CASHOUT), "account_id", 90, "agent_id", inc=True),
    "f.bills_20m": _count(_fs(BILL_PAY), "account_id", 20),
    "f.card_30m": _count(_fs(CARD_TXN), "card_id", 30),
    "f.card_cnt_5m": _count(_fs(CARD_TXN), "card_id", 5),
    "f.card_count_10m": _count(_fs(CARD_TXN), "card_id", 10),
    "f.card_max_120m": _max(_fs(CARD_TXN), "card_id", 120, inc=True),
    "f.card_max_30m": _max(_fs(CARD_TXN), "card_id", 30),
    "f.card_txn_15m": _count(_fs(CARD_TXN), "card_id", 15),
    "f.cash_count_60m": _count(_fs(MFS_CASHOUT), "customer.id", 60),
    "f.cash_max_45m": _max(_fs(MFS_CASHOUT), "account_id", 45),
    "f.cashouts_10m": _count(_fs(MFS_CASHOUT), "account_id", 10),
    "f.cp_senders_30m": _distinct(_fs(TRANSFER), "counterparty.account_id", 30, "account_id", inc=True),
    "f.cust_amt_60m": _sum(_fs(TRANSFER, LOGIN), "customer.id", 60),
    "f.dev_big_60m": _count(_fs(TRANSFER, MFS_CASHOUT), "device_id", 60, (("amount", "gte", 10000),)),
    "f.dev_fail_30m": _count(_fs(LOGIN), "device_id", 30, _FAILED),
    "f.dev_people_60m": _distinct(_fs(LOGIN, TRANSFER), "device_id", 60, "customer.id"),
    "f.devices_60m": _distinct(_fs(LOGIN), "customer.id", 60, "device_id"),
    "f.failed_25m": _count(_fs(LOGIN), "customer.id", 25, _FAILED),
    "f.last_memo": _latest(_fs(TRANSFER), "account_id", "memo"),
    "f.last_out_memo": _latest(_fs(TRANSFER, MFS_CASHOUT), "account_id", "memo"),
    "f.last_reset_method": _latest(_fs(PASSWORD_RESET), "customer.id", "method"),
    "f.mins_since_device_change": _since(_fs(DEVICE_CHANGE), "customer.id"),
    "f.mins_since_fail": _since(_fs(LOGIN), "customer.id", _FAILED),
    "f.mins_since_login": _since(_fs(LOGIN), "customer.id", _OK),
    "f.mins_since_out": _since(_OUT, "account_id"),
    "f.mins_since_reset": _since(_fs(PASSWORD_RESET), "customer.id"),
    "f.mins_since_sim_swap": _since(_fs(SIM_SWAP), "customer.id"),
    "f.new_device": _latest(_fs(DEVICE_CHANGE), "customer.id", "new_device_id"),
    "f.out_cnt_60m": _count(_OUT, "account_id", 60),
    "f.out_new_sum_90m": _sum(_fs(TRANSFER), "account_id", 90, (("counterparty.first_seen", "missing", None),)),
    "f.out_sum_30m_inc": _sum(_OUT, "account_id", 30, inc=True),
    "f.payers_60m": _distinct(_fs(TRANSFER), "counterparty.account_id", 60, "account_id"),
    "f.senders_15m": _distinct(_fs(TRANSFER), "counterparty.account_id", 15, "account_id", inc=True),
    "f.senders_to_cp_60m": _distinct(_fs(TRANSFER), "counterparty.account_id", 60, "account_id", inc=True),
    "f.small_card_10m": _count(_fs(CARD_TXN), "card_id", 10, (("amount", "lte", 100),)),
    "f.tr_max_60m": _max(_fs(TRANSFER), "account_id", 60),
}
for _n in (20, 30, 45, 60):
    FEATURE_SPECS[f"f.failed_logins_{_n}m"] = _count(_fs(LOGIN), "customer.id", _n, _FAILED)
for _n in (10, 15, 20, 25, 30):
    FEATURE_SPECS[f"f.out_count_{_n}m"] = _count(_OUT, "account_id", _n)
for _n in (15, 30, 60, 90):
    FEATURE_SPECS[f"f.out_sum_{_n}m"] = _sum(_OUT, "account_id", _n)


def _is_int(value: Any) -> bool:
    return type(value) is int


def _same(a: Any, b: Any) -> bool:
    """Equal and of the same JSON type (True is not 1)."""
    return type(a) is type(b) and a == b


def _passes(body: Any, where: tuple[tuple[str, str, Any], ...]) -> bool:
    for path, op, expected in where:
        value = get_path(body, path)
        if op == "missing":
            if value is not MISSING:
                return False
        elif value is MISSING:
            return False
        elif op == "eq":
            if not _same(value, expected):
                return False
        elif op == "gte":
            if not _is_int(value) or value < expected:
                return False
        elif op == "lte":
            if not _is_int(value) or value > expected:
                return False
        else:
            return False
    return True


def _qualifies(event_type: str, body: Any, spec: FeatureSpec, key_value: Any) -> bool:
    """Past (or current) event has the right type, the same key value and passes the filter."""
    if event_type not in spec.event_types:
        return False
    if not _same(get_path(body, spec.key), key_value):
        return False
    return _passes(body, spec.where)


def _canonical(value: Any) -> str:
    """Hashable identity where values of different types differ (1, "1", True, 1.0)."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _matching(spec: FeatureSpec, ctx: FactContext, key_value: Any) -> list[StoredEvent]:
    """Earlier qualifying events inside the window, in seq order."""
    now = ctx.event.ts
    found = []
    for past in ctx.history:
        if not _qualifies(past.type, past.body, spec, key_value):
            continue
        if spec.window_min is not None and not in_window(past.ts, now, spec.window_min):
            continue
        found.append(past)
    return found


def _bodies(spec: FeatureSpec, ctx: FactContext, key_value: Any) -> list[Any]:
    """Bodies of every event that counts: windowed history, plus the current one if allowed."""
    bodies = [p.body for p in _matching(spec, ctx, key_value)]
    event = ctx.event
    if spec.include_current and _qualifies(event.type, event.body, spec, key_value):
        bodies.append(event.body)
    return bodies


def compute_feature(name: str, ctx: FactContext) -> Any:
    """Value of feature `name` for ctx.event; MISSING if undefined or the key is absent."""
    spec = FEATURE_SPECS.get(name)
    if spec is None:
        return MISSING
    key_value = get_path(ctx.event.body, spec.key)
    if key_value is MISSING:
        return MISSING
    field = spec.field or ""  # every field-reading aggregation has a field (FEATURE_SPECS test)

    if spec.agg in ("latest_field", "mins_since"):
        latest = None
        for past in reversed(ctx.history):
            if _qualifies(past.type, past.body, spec, key_value):
                latest = past
                break
        if latest is None:
            return MISSING
        if spec.agg == "mins_since":
            return whole_minutes(latest.ts, ctx.event.ts)
        return get_path(latest.body, field)  # absent/null -> MISSING, no fallback

    bodies = _bodies(spec, ctx, key_value)
    if spec.agg == "count":
        return len(bodies)
    if spec.agg == "distinct":
        values = {_canonical(v) for b in bodies if (v := get_path(b, field)) is not MISSING}
        return len(values)
    amounts = [v for b in bodies if _is_int(v := get_path(b, field))]
    if spec.agg == "sum":
        return sum(amounts)
    if spec.agg == "max":
        return max(amounts) if amounts else spec.empty
    return MISSING
