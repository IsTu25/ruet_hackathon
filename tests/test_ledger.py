"""Ledger (Person A): §10.1, §10.3–10.5."""

from datetime import datetime

from app.ledger import Ledger
from app.timeutil import DHAKA


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 10, hour, minute, tzinfo=DHAKA)


def ledger(cap: int = 2) -> Ledger:
    return Ledger(available={"A-1": 1000, "A-2": 0}, hold_capacity_per_hour=cap)


def test_credit_and_debit_change_available_balance():
    led = ledger()
    led.credit("A-1", 500)
    led.debit("A-1", 300)
    assert led.balance("A-1") == 1200


def test_can_afford_compares_available_with_amount():
    led = ledger()
    assert led.can_afford("A-1", 1000) and not led.can_afford("A-1", 1001)


def test_reserve_lowers_available_until_verdict():
    led = ledger()
    led.reserve(7, "A-1", 400, internal_to=None)
    assert led.balance("A-1") == 600


def test_fraud_verdict_releases_reservation():
    led = ledger()
    led.reserve(7, "A-1", 400, internal_to="A-2")
    assert led.resolve(7, "FRAUD") is True
    assert (led.balance("A-1"), led.balance("A-2")) == (1000, 0)


def test_legit_verdict_captures_and_credits_internal_receiver():
    led = ledger()
    led.reserve(7, "A-1", 400, internal_to="A-2")
    assert led.resolve(7, "LEGIT") is True
    assert (led.balance("A-1"), led.balance("A-2")) == (600, 400)


def test_repeated_or_unknown_verdict_has_no_effect():
    led = ledger()
    led.reserve(7, "A-1", 400, internal_to=None)
    led.resolve(7, "FRAUD")
    assert led.resolve(7, "FRAUD") is False and led.resolve(99, "LEGIT") is False
    assert led.balance("A-1") == 1000


def test_hold_capacity_is_per_dhaka_hour_and_never_returns():
    led = ledger(cap=2)
    assert led.take_capacity(at(23, 1)) and led.take_capacity(at(23, 59))
    assert not led.take_capacity(at(23, 30))
    led.reserve(1, "A-1", 1, internal_to=None)
    led.resolve(1, "FRAUD")                       # resolving does not give capacity back
    assert not led.take_capacity(at(23, 45))
    assert led.take_capacity(at(0, 5).replace(day=11))


def test_freeze_is_permanent():
    led = ledger()
    led.freeze("A-1")
    assert led.is_frozen("A-1") and not led.is_frozen("A-2")
