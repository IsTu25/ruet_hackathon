"""Frozen contracts (shared). These must stay green for both people."""

from datetime import date

from app.compiler.keywords import DEFINED_FACTS, FEATURES, is_defined
from app.models import MISSING, CompiledRule, CompiledRuleset
from app.sequencer import payload_key
from app.timeutil import (dhaka_days_between, dhaka_hour, in_window, parse_date, parse_ts,
                          whole_minutes)


def _rule(rid: str, priority: int, enabled: bool = True) -> CompiledRule:
    return CompiledRule(rid, priority, enabled, {"all": []}, "APPROVE", "NONE", False, False)


def test_active_rules_sorted_by_priority_then_id_and_skip_disabled():
    ruleset = CompiledRuleset("v", "APPROVE", "NONE",
                              (_rule("B", 10), _rule("A", 10), _rule("C", 5), _rule("D", 1, False)))
    assert [r.id for r in ruleset.active_rules()] == ["C", "A", "B"]


def test_without_rules_keeps_only_default():
    ruleset = CompiledRuleset.without_rules(
        {"version": "R-1", "default": {"decision": "HOLD", "reason": "NONE"}, "rules": []})
    assert (ruleset.default_decision, ruleset.rules) == ("HOLD", ())


def test_missing_is_falsy_singleton():
    assert not MISSING and MISSING is type(MISSING)()


def test_parse_ts_strict():
    assert parse_ts("2026-12-10T23:20:00+06:00") is not None
    assert parse_ts("2026-12-10 23:20:00") is None
    assert parse_ts("2026-13-10T23:20:00+06:00") is None
    assert parse_ts(1234) is None


def test_parse_date():
    assert parse_date("2026-12-01") == date(2026, 12, 1)
    assert parse_date(None) is None


def test_time_helpers_match_night0():
    swap = parse_ts("2026-12-10T23:05:00+06:00")
    transfer = parse_ts("2026-12-10T23:20:00+06:00")
    first_fail = parse_ts("2026-12-10T22:40:00+06:00")
    assert whole_minutes(swap, transfer) == 15
    assert in_window(first_fail, transfer, 45)
    assert in_window(parse_ts("2026-12-10T22:35:00+06:00"), transfer, 45)      # boundary included
    assert not in_window(parse_ts("2026-12-10T22:34:59+06:00"), transfer, 45)
    assert dhaka_hour(transfer) == 23
    assert dhaka_days_between(date(2026, 12, 9), transfer) == 1


def test_payload_key_ignores_received_at():
    a = {"seq": 1, "type": "LOGIN", "received_at": "x"}
    b = {"type": "LOGIN", "seq": 1, "received_at": "y"}
    assert payload_key(a) == payload_key(b)


def test_keyword_table_counts():
    assert len(FEATURES) == 36 + 4 + 5 + 4
    assert "f.failed_logins_45m" in DEFINED_FACTS
    assert not is_defined("f.failed_logins_40m")
    assert is_defined("event.customer.segment")
