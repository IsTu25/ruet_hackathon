"""§8.4 validation (Person A). Each case mutates one valid event so it has exactly one problem."""

import copy

import pytest

from app.errors import ApiError
from app.validation import validate_accounts, validate_event

CUSTOMER = {
    "id": "C-113", "segment": "SALARIED", "age_band": "26-35", "avg_monthly_out": 30000,
    "home_geo": "Rajshahi", "account_age_days": 1460, "last_active_days": 1,
}
ENV = {"session_id": "S-1", "ts": "2026-12-10T23:20:00+06:00",
       "received_at": "2026-12-10T23:20:03+06:00"}

VALID = {
    "SESSION_START": {"seq": 1, "config": {
        "night_start": "2026-12-10T22:30:00+06:00", "night_end": "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": 5, "gap_timeout_ms": 1500,
        "accounts": [{"account_id": "A-113", "customer_id": "C-113", "balance": 80000}],
        "rules": {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"},
                  "rules": [{"id": "R1", "priority": 10, "enabled": True, "text": "x"}]}}},
    "SESSION_END": {},
    "RULES_UPDATE": {"rules": {"version": "R-2", "default": {"decision": "APPROVE", "reason": "NONE"},
                               "rules": []}},
    "ANALYST_VERDICT": {"ref_seq": 6, "verdict": "FRAUD"},
    "LOGIN": {"customer": CUSTOMER, "device_id": "D-1", "geo": "Dhaka", "success": False},
    "SIM_SWAP": {"customer": CUSTOMER},
    "DEVICE_CHANGE": {"customer": CUSTOMER, "old_device_id": "D-1", "new_device_id": "D-2"},
    "PASSWORD_RESET": {"customer": CUSTOMER, "device_id": "D-1", "method": "SMS_OTP"},
    "BENEFICIARY_ADD": {"customer": CUSTOMER,
                        "beneficiary": {"account_id": "X-1", "bank": "B", "name": "N"}},
    "TRANSFER": {"customer": CUSTOMER, "account_id": "A-113", "amount": 15000, "rail": "NPSB",
                 "device_id": "D-1", "geo": "Dhaka", "memo": "invest bonus",
                 "counterparty": {"account_id": "X-771", "bank": "Eastern Bank",
                                  "name": "Rakib Traders", "first_seen": None}},
    "MFS_CASHOUT": {"customer": CUSTOMER, "account_id": "A-113", "amount": 500,
                    "agent_id": "AG-1", "geo": "Dhaka"},
    "CARD_TXN": {"customer": CUSTOMER, "account_id": "A-113", "amount": 90, "card_id": "K-1",
                 "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"},
                 "entry_mode": "ONLINE"},
    "BILL_PAY": {"customer": CUSTOMER, "account_id": "A-113", "amount": 900,
                 "biller_category": "ELECTRICITY"},
    "SALARY_CREDIT": {"customer": CUSTOMER, "account_id": "A-113", "amount": 50000, "source": "ACME"},
    "REMITTANCE_IN": {"customer": CUSTOMER, "account_id": "A-113", "amount": 20000,
                      "source_country": "AE"},
}


def event(kind: str, seq: int = 2) -> dict:
    return {**copy.deepcopy(ENV), "seq": seq, "type": kind, **copy.deepcopy(VALID[kind])}


def code_of(payload: dict) -> str:
    with pytest.raises(ApiError) as err:
        validate_event(payload)
    assert err.value.status == 400
    return err.value.code


def without(payload: dict, *path: str) -> dict:
    node = payload
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]
    return payload


def with_value(payload: dict, value, *path: str) -> dict:
    node = payload
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return payload


@pytest.mark.parametrize("kind", sorted(VALID))
def test_every_valid_event_type_passes(kind):
    validate_event(event(kind))


def test_memo_absent_or_null_is_valid():
    validate_event(without(event("TRANSFER"), "memo"))
    validate_event(with_value(event("TRANSFER"), None, "memo"))


def test_extra_unknown_fields_are_ignored():
    validate_event({**event("LOGIN"), "something_new": [1, 2]})


@pytest.mark.parametrize("field", ["session_id", "seq", "type", "ts", "received_at"])
def test_missing_envelope_field(field):
    assert code_of(without(event("LOGIN"), field)) == "MISSING_FIELD"


@pytest.mark.parametrize("field", ["session_id", "seq", "type", "ts", "received_at"])
def test_null_envelope_field_is_missing(field):
    assert code_of(with_value(event("LOGIN"), None, field)) == "MISSING_FIELD"


def test_unknown_type():
    assert code_of(with_value(event("LOGIN"), "WIRE", "type")) == "UNKNOWN_TYPE"


@pytest.mark.parametrize("kind,path", [
    ("TRANSFER", ("amount",)), ("TRANSFER", ("rail",)), ("TRANSFER", ("counterparty",)),
    ("TRANSFER", ("counterparty", "first_seen")), ("TRANSFER", ("customer", "home_geo")),
    ("LOGIN", ("success",)), ("CARD_TXN", ("merchant", "country")), ("SIM_SWAP", ("customer",)),
    ("ANALYST_VERDICT", ("ref_seq",)), ("SESSION_START", ("config",)),
    ("SESSION_START", ("config", "accounts")), ("RULES_UPDATE", ("rules",)),
    ("BENEFICIARY_ADD", ("beneficiary", "account_id")), ("MFS_CASHOUT", ("agent_id",)),
])
def test_missing_type_field(kind, path):
    assert code_of(without(event(kind), *path)) == "MISSING_FIELD"


def test_null_required_field_is_missing():
    assert code_of(with_value(event("TRANSFER"), None, "geo")) == "MISSING_FIELD"


@pytest.mark.parametrize("value", [0, -5, 15000.5, 15000.0, True, "15000"])
def test_bad_amount_is_invalid(value):
    assert code_of(with_value(event("TRANSFER"), value, "amount")) == "INVALID_FIELD"


@pytest.mark.parametrize("kind,path,value", [
    ("TRANSFER", ("rail",), "SWIFT"),
    ("CARD_TXN", ("entry_mode",), "ATM"),
    ("ANALYST_VERDICT", ("verdict",), "MAYBE"),
    ("LOGIN", ("customer", "segment"), "VIP"),
    ("LOGIN", ("customer", "age_band"), "70+"),
    ("LOGIN", ("success",), "false"),
    ("LOGIN", ("success",), 0),
    ("LOGIN", ("ts",), "2026-12-10 23:20:00"),
    ("LOGIN", ("received_at",), "yesterday"),
    ("LOGIN", ("seq",), "2"),
    ("LOGIN", ("seq",), 0),
    ("LOGIN", ("seq",), True),
    ("LOGIN", ("session_id",), 14),
    ("LOGIN", ("device_id",), 7),
    ("LOGIN", ("customer",), "C-113"),
    ("TRANSFER", ("memo",), 5),
    ("TRANSFER", ("counterparty", "first_seen"), "10/12/2026"),
    ("TRANSFER", ("customer", "avg_monthly_out"), -1),
    ("ANALYST_VERDICT", ("ref_seq",), "6"),
    ("SESSION_START", ("config", "gap_timeout_ms"), "1500"),
    ("SESSION_START", ("config", "accounts"), {"A-1": 5}),
    ("SESSION_START", ("config", "night_start"), "tonight"),
    ("RULES_UPDATE", ("rules",), "decline everything"),
])
def test_invalid_field(kind, path, value):
    assert code_of(with_value(event(kind), value, *path)) == "INVALID_FIELD"


def test_counterparty_first_seen_date_is_valid():
    validate_event(with_value(event("TRANSFER"), "2026-11-02", "counterparty", "first_seen"))


def test_type_not_a_string_is_unknown_type():
    assert code_of(with_value(event("LOGIN"), 5, "type")) == "UNKNOWN_TYPE"


ACCOUNTS = frozenset({"A-113", "A-200"})


def test_known_account_passes():
    validate_accounts(event("TRANSFER"), ACCOUNTS)
    validate_accounts(event("LOGIN"), ACCOUNTS)   # not a money event: nothing to check


@pytest.mark.parametrize("kind", ["TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY",
                                  "SALARY_CREDIT", "REMITTANCE_IN"])
def test_money_event_with_unknown_account(kind):
    payload = with_value(event(kind), "A-999", "account_id")
    with pytest.raises(ApiError) as err:
        validate_accounts(payload, ACCOUNTS)
    assert (err.value.status, err.value.code) == (400, "UNKNOWN_ACCOUNT")


def test_internal_transfer_to_unknown_account():
    payload = with_value(event("TRANSFER"), "INTERNAL", "rail")
    with_value(payload, "A-999", "counterparty", "account_id")
    with pytest.raises(ApiError) as err:
        validate_accounts(payload, ACCOUNTS)
    assert err.value.code == "UNKNOWN_ACCOUNT"


def test_internal_transfer_to_known_account_passes():
    payload = with_value(event("TRANSFER"), "INTERNAL", "rail")
    with_value(payload, "A-200", "counterparty", "account_id")
    validate_accounts(payload, ACCOUNTS)


def test_external_transfer_to_x_account_passes():
    validate_accounts(event("TRANSFER"), ACCOUNTS)   # X-771 on NPSB is fine
