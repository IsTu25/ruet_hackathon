"""Built-in facts + event.* lookup (Person B). Plan: "Facts" section + review fixes 6, 7.

Contract with Person A:
    lookup = make_lookup(ctx)   # memoised per event; returns MISSING for absent/null/undefined
    to_json(value)              # MISSING -> None for the "facts" response field
"""

from collections.abc import Callable
from typing import Any

from app.constants import BENEFICIARY_ADD, MONEY_OUT_TYPES, TRANSFER
from app.features import compute_feature, get_path
from app.models import MISSING, FactContext
from app.timeutil import dhaka_days_between, dhaka_hour, parse_date, whole_minutes


def make_lookup(ctx: FactContext) -> Callable[[str], Any]:
    cache: dict[str, Any] = {}

    def lookup(name: str) -> Any:
        if name not in cache:
            cache[name] = _resolve(name, ctx)
        return cache[name]

    return lookup


def to_json(value: Any) -> Any:
    return None if value is MISSING else value


def _resolve(name: str, ctx: FactContext) -> Any:
    if name.startswith("event."):
        value = get_path(ctx.event.body, name[len("event."):])
        # Objects/arrays are not addressable facts.
        return MISSING if isinstance(value, (dict, list)) else value
    if name.startswith("f."):
        return compute_feature(name, ctx)
    builtin = _BUILT_INS.get(name)
    return MISSING if builtin is None else builtin(ctx)


def _balance(ctx: FactContext) -> Any:
    if ctx.event.type not in MONEY_OUT_TYPES or ctx.available_balance is None:
        return MISSING
    return ctx.available_balance


def _hour(ctx: FactContext) -> Any:
    return dhaka_hour(ctx.event.ts) if ctx.event.type in MONEY_OUT_TYPES else MISSING


def _geo_is_home(ctx: FactContext) -> Any:
    if ctx.event.type not in MONEY_OUT_TYPES:
        return MISSING
    geo = get_path(ctx.event.body, "geo")
    home = get_path(ctx.event.body, "customer.home_geo")
    if geo is MISSING or home is MISSING:
        return MISSING
    return geo == home


def _amount_pct(ctx: FactContext) -> Any:
    if ctx.event.type not in MONEY_OUT_TYPES:
        return MISSING
    amount = get_path(ctx.event.body, "amount")
    avg = get_path(ctx.event.body, "customer.avg_monthly_out")
    if type(amount) is not int or type(avg) is not int:
        return MISSING
    return amount * 100 // max(1, avg)


def _payee(ctx: FactContext) -> Any:
    return get_path(ctx.event.body, "counterparty.account_id") if ctx.event.type == TRANSFER else MISSING


def _is_new(ctx: FactContext) -> Any:
    body = ctx.event.body
    cp = body.get("counterparty")
    if ctx.event.type != TRANSFER or not isinstance(cp, dict) or "first_seen" not in cp:
        return MISSING
    return cp["first_seen"] is None


def _first_seen_days(ctx: FactContext) -> Any:
    if ctx.event.type != TRANSFER:
        return MISSING
    first = parse_date(get_path(ctx.event.body, "counterparty.first_seen"))
    return MISSING if first is None else dhaka_days_between(first, ctx.event.ts)


def _confirmed_fraud(ctx: FactContext) -> Any:
    payee = _payee(ctx)
    if payee is MISSING:
        return MISSING
    return payee in ctx.confirmed_fraud_payees


def _mins_since_beneficiary_add(ctx: FactContext) -> Any:
    payee = _payee(ctx)
    customer = get_path(ctx.event.body, "customer.id")
    if payee is MISSING or customer is MISSING:
        return MISSING
    for past in reversed(ctx.history):
        if (past.type == BENEFICIARY_ADD
                and get_path(past.body, "customer.id") == customer
                and get_path(past.body, "beneficiary.account_id") == payee):
            return whole_minutes(past.ts, ctx.event.ts)
    return MISSING


_BUILT_INS: dict[str, Callable[[FactContext], Any]] = {
    "account.balance": _balance,
    "txn.hour": _hour,
    "txn.geo_is_home": _geo_is_home,
    "txn.amount_pct_of_monthly_avg": _amount_pct,
    "counterparty.is_new": _is_new,
    "counterparty.first_seen_days": _first_seen_days,
    "counterparty.confirmed_fraud": _confirmed_fraud,
    "counterparty.mins_since_beneficiary_add": _mins_since_beneficiary_add,
}
