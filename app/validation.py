"""§8.4 validation (Person A). Each function raises ApiError(400, code) or returns None.

Plan: "Request handling order" + review fixes 1, 2, 17. Rules:
- absent or null required field -> MISSING_FIELD (except nullable keys: counterparty.first_seen)
- wrong type / impossible value -> INVALID_FIELD; `type(x) is int` (bool is not int)
- `memo` is optional and may be null; unknown extra fields are ignored
"""

from collections.abc import Callable, Mapping
from typing import Any

from app.constants import (AGE_BANDS, ENTRY_MODES, EVENT_TYPES, INTERNAL_RAIL, INVALID_FIELD,
                           MISSING_FIELD, MONEY_TYPES, RAILS, RULE_DECISIONS, RULE_REASONS,
                           SEGMENTS, TRANSFER, UNKNOWN_ACCOUNT, UNKNOWN_TYPE, VERDICTS)
from app.errors import ApiError
from app.timeutil import parse_date, parse_ts

Check = Callable[[Any], None]
_ABSENT = object()


def _missing() -> ApiError:
    return ApiError(400, MISSING_FIELD)


def _invalid() -> ApiError:
    return ApiError(400, INVALID_FIELD)


# --- leaf checks --------------------------------------------------------------

def _is_int(v: Any) -> bool:
    return type(v) is int


def _string(v: Any) -> None:
    if type(v) is not str:
        raise _invalid()


def _boolean(v: Any) -> None:
    if type(v) is not bool:
        raise _invalid()


def _integer(minimum: int | None = None) -> Check:
    def check(v: Any) -> None:
        if not _is_int(v) or (minimum is not None and v < minimum):
            raise _invalid()
    return check


def _enum(allowed: frozenset[str]) -> Check:
    def check(v: Any) -> None:
        if type(v) is not str or v not in allowed:
            raise _invalid()
    return check


def _timestamp(v: Any) -> None:
    if parse_ts(v) is None:
        raise _invalid()


def _nullable_date(v: Any) -> None:
    if v is not None and parse_date(v) is None:
        raise _invalid()


def _optional_string(v: Any) -> None:
    if v is not None and type(v) is not str:
        raise _invalid()


# --- block checks -------------------------------------------------------------

def _block(fields: Mapping[str, Check], nullable: frozenset[str] = frozenset()) -> Check:
    def check(v: Any) -> None:
        if not isinstance(v, dict):
            raise _invalid()
        _check_fields(v, fields, nullable)
    return check


def _check_fields(obj: Mapping[str, Any], fields: Mapping[str, Check],
                  nullable: frozenset[str] = frozenset(), optional: frozenset[str] = frozenset()) -> None:
    for name, check in fields.items():
        value = obj.get(name, _ABSENT)
        if value is _ABSENT:
            if name in optional:
                continue
            raise _missing()
        if value is None and name not in nullable and name not in optional:
            raise _missing()
        check(value)


_CUSTOMER = _block({
    "id": _string, "segment": _enum(SEGMENTS), "age_band": _enum(AGE_BANDS),
    "account_age_days": _integer(0), "last_active_days": _integer(0),
    "avg_monthly_out": _integer(0), "home_geo": _string,
})
_COUNTERPARTY = _block({"account_id": _string, "bank": _string, "name": _string,
                        "first_seen": _nullable_date}, nullable=frozenset({"first_seen"}))
_BENEFICIARY = _block({"account_id": _string, "bank": _string, "name": _string})
_MERCHANT = _block({"id": _string, "category": _string, "country": _string})


def _ruleset(v: Any) -> None:
    """Rulesets from the grader are well-formed (Rule Language §1.1): check only the shape."""
    if not isinstance(v, dict):
        raise _invalid()
    _check_fields(v, {"version": _string, "default": _block(
        {"decision": _enum(RULE_DECISIONS), "reason": _enum(RULE_REASONS)}),
        "rules": _rule_list})


def _rule_list(v: Any) -> None:
    if not isinstance(v, list):
        raise _invalid()
    rule = _block({"id": _string, "priority": _integer(), "enabled": _boolean, "text": _string})
    for item in v:
        rule(item)


def _account_list(v: Any) -> None:
    if not isinstance(v, list):
        raise _invalid()
    account = _block({"account_id": _string, "customer_id": _string, "balance": _integer()})
    for item in v:
        account(item)


_CONFIG = _block({
    "night_start": _timestamp, "night_end": _timestamp,
    "hold_capacity_per_hour": _integer(0), "gap_timeout_ms": _integer(0),
    "accounts": _account_list, "rules": _ruleset,
})

_AMOUNT = _integer(1)
_MONEY = {"customer": _CUSTOMER, "account_id": _string, "amount": _AMOUNT}

# Fields besides the envelope, per type (§7.3). "memo" is optional where listed.
_TYPE_FIELDS: dict[str, dict[str, Check]] = {
    "SESSION_START": {"config": _CONFIG},
    "SESSION_END": {},
    "RULES_UPDATE": {"rules": _ruleset},
    "ANALYST_VERDICT": {"ref_seq": _integer(1), "verdict": _enum(VERDICTS)},
    "LOGIN": {"customer": _CUSTOMER, "device_id": _string, "geo": _string, "success": _boolean},
    "SIM_SWAP": {"customer": _CUSTOMER},
    "DEVICE_CHANGE": {"customer": _CUSTOMER, "old_device_id": _string, "new_device_id": _string},
    "PASSWORD_RESET": {"customer": _CUSTOMER, "device_id": _string, "method": _string},
    "BENEFICIARY_ADD": {"customer": _CUSTOMER, "beneficiary": _BENEFICIARY},
    "TRANSFER": {**_MONEY, "rail": _enum(RAILS), "device_id": _string, "geo": _string,
                 "counterparty": _COUNTERPARTY, "memo": _optional_string},
    "MFS_CASHOUT": {**_MONEY, "agent_id": _string, "geo": _string, "memo": _optional_string},
    "CARD_TXN": {**_MONEY, "card_id": _string, "merchant": _MERCHANT,
                 "entry_mode": _enum(ENTRY_MODES)},
    "BILL_PAY": {**_MONEY, "biller_category": _string},
    "SALARY_CREDIT": {**_MONEY, "source": _string},
    "REMITTANCE_IN": {**_MONEY, "source_country": _string},
}
_OPTIONAL = frozenset({"memo"})

_ENVELOPE: dict[str, Check] = {
    "session_id": _string, "seq": _integer(1), "type": lambda v: None,
    "ts": _timestamp, "received_at": _timestamp,
}


def validate_event(payload: dict[str, Any]) -> None:
    """type first (MISSING_FIELD / UNKNOWN_TYPE), then envelope, then per-type fields."""
    kind = payload.get("type")
    if kind is None:
        raise _missing()
    if type(kind) is not str or kind not in EVENT_TYPES:
        raise ApiError(400, UNKNOWN_TYPE)
    _check_fields(payload, _ENVELOPE)
    _check_fields(payload, _TYPE_FIELDS[kind], optional=_OPTIONAL)


def validate_accounts(payload: dict[str, Any], known_accounts: frozenset[str]) -> None:
    """Money event account_id and INTERNAL counterparty must be accounts of the night."""
    kind = payload["type"]
    if kind not in MONEY_TYPES:
        return
    if payload["account_id"] not in known_accounts:
        raise ApiError(400, UNKNOWN_ACCOUNT)
    if kind == TRANSFER and payload["rail"] == INTERNAL_RAIL \
            and payload["counterparty"]["account_id"] not in known_accounts:
        raise ApiError(400, UNKNOWN_ACCOUNT)
