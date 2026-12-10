import pytest

from app.evaluator import eval_condition, evaluate, facts_read
from app.models import MISSING, CompiledRule, CompiledRuleset


def L(**facts):
    return lambda name: facts.get(name, MISSING)


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


def check(fact_value, op, value):
    return eval_condition(leaf("x", op, value), L(x=fact_value))


@pytest.mark.parametrize("fact,op,value,expected", [
    (5, "eq", 5, True), (5, "eq", 6, False), (5, "neq", 6, True), (5, "neq", 5, False),
    ("a", "eq", "a", True), ("a", "eq", "A", False), ("a ", "eq", "a", False),
    (True, "eq", True, True), (False, "neq", True, True),
    (5, "gt", 4, True), (5, "gt", 5, False), (5, "gte", 5, True), (5, "lt", 6, True),
    (5, "lt", 5, False), (5, "lte", 5, True), (2**40, "gt", 2**33, True), (-5, "lt", -4, True),
    (5, "in", [1, 5], True), (5, "in", [1, 2], False), (5, "in", [], False),
    (5, "not_in", [1, 2], True), (5, "not_in", [5], False), (5, "not_in", [], True),
    ("Cash me", "contains_any", ["cash"], True), ("x", "contains_any", ["cash"], False),
    ("x", "contains_any", [], False), ("x", "contains_any", [""], True), ("", "contains_any", [""], True),
    ("café", "contains_any", ["CAFÉ"], True),
    ("BANGLA টাকা", "contains_any", ["টাকা"], True),
])
def test_leaf_truth_table(fact, op, value, expected):
    assert check(fact, op, value) is expected


@pytest.mark.parametrize("fact,op,value", [
    (True, "eq", 1), (1, "eq", True), (1, "neq", True), (True, "gt", 0), (5, "gt", True),
    (5, "eq", "5"), ("5", "neq", 6), ("7", "gt", 3), (5, "in", ["5"]), (True, "in", [1]),
    (5, "contains_any", ["5"]), (5, "eq", None), ("a", "in", "a"),
    (5, "unknown_op", 5),
])
def test_wrong_type_is_false_including_neq_and_not_in(fact, op, value):
    assert check(fact, op, value) is False


def test_bool_not_in_numbers_is_true_because_no_element_equals():
    assert check(True, "not_in", [1]) is True


@pytest.mark.parametrize("op", ["eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any"])
def test_missing_fact_is_false_for_every_operator(op):
    assert eval_condition(leaf("x", op, [1] if op in ("in", "not_in", "contains_any") else 1), L()) is False


def test_null_fact_counts_as_missing():
    assert eval_condition(leaf("x", "neq", 1), L(x=None)) is False
    assert eval_condition(leaf("x", "is_missing"), L(x=None)) is True


def test_is_missing():
    assert eval_condition(leaf("x", "is_missing"), L()) is True
    assert eval_condition(leaf("x", "is_missing"), L(x=0)) is False
    assert eval_condition(leaf("x", "is_missing"), L(x="")) is False
    assert eval_condition(leaf("x", "is_missing", 123), L()) is True  # value ignored


def test_not_turns_missing_false_into_true():
    assert eval_condition({"not": leaf("x", "neq", 1)}, L()) is True
    assert eval_condition({"not": leaf("x", "eq", 1)}, L(x=1)) is False


def test_all_any_not_and_empty_groups():
    t, f = leaf("x", "eq", 1), leaf("x", "eq", 2)
    look = L(x=1)
    assert eval_condition({"all": [t, t]}, look) and not eval_condition({"all": [t, f]}, look)
    assert eval_condition({"any": [f, t]}, look) and not eval_condition({"any": [f, f]}, look)
    assert eval_condition({"all": []}, look) is True
    assert eval_condition({"any": []}, look) is False
    assert eval_condition({"not": {"any": []}}, look) is True


def test_malformed_condition_is_false_never_raises():
    for bad in ({}, {"fact": 1, "op": "eq"}, {"all": 3}, {"any": None}, {"op": "eq"}, None):
        assert eval_condition(bad, L(x=1)) is False  # type: ignore[arg-type]


# --- evaluate ---------------------------------------------------------------
def rule(id, priority=10, when=None, decision="DECLINE", reason="ACCOUNT_TAKEOVER", freeze=False,
         stop=False, enabled=True):
    return CompiledRule(id, priority, enabled, when or leaf("x", "eq", 1), decision, reason, freeze, stop)


def rs(*rules, default=("APPROVE", "NONE")):
    return CompiledRuleset("R", default[0], default[1], tuple(rules))


def test_no_match_gives_default():
    r = evaluate(rs(rule("a"), default=("HOLD", "MULE_ACTIVITY")), L(x=2))
    assert (r.decision, r.reason_codes, r.matched_rules, r.freeze) == ("HOLD", ("MULE_ACTIVITY",), (), False)


def test_empty_ruleset_gives_default():
    assert evaluate(rs(), L()).decision == "APPROVE"


def test_priority_then_id_codepoint_order_and_disabled_skipped():
    r = evaluate(rs(rule("b", 5), rule("B", 5), rule("a", 9), rule("z", 1, enabled=False)), L(x=1))
    assert r.matched_rules == ("B", "b", "a")


def test_stop_only_when_stop_rule_matches():
    rules = (rule("a", 1, stop=True, when=leaf("x", "eq", 99)), rule("b", 2), rule("c", 3))
    assert evaluate(rs(*rules), L(x=1)).matched_rules == ("b", "c")
    rules = (rule("a", 1, stop=True), rule("b", 2))
    assert evaluate(rs(*rules), L(x=1)).matched_rules == ("a",)


def test_multi_match_takes_most_severe_decision():
    r = evaluate(rs(rule("a", 1, decision="HOLD"), rule("b", 2, decision="DECLINE"), rule("c", 3, decision="APPROVE")), L(x=1))
    assert r.decision == "DECLINE"
    r = evaluate(rs(rule("a", 1, decision="APPROVE", reason="NONE"), rule("b", 2, decision="HOLD")), L(x=1))
    assert r.decision == "HOLD"


def test_reasons_in_order_deduped_and_none_dropped_when_fraud_present():
    r = evaluate(rs(rule("a", 1, reason="NONE"), rule("b", 2, reason="MULE_ACTIVITY"),
                    rule("c", 3, reason="ACCOUNT_TAKEOVER"), rule("d", 4, reason="MULE_ACTIVITY")), L(x=1))
    assert r.reason_codes == ("MULE_ACTIVITY", "ACCOUNT_TAKEOVER")


def test_none_kept_when_only_none():
    r = evaluate(rs(rule("a", 1, decision="APPROVE", reason="NONE")), L(x=1))
    assert r.reason_codes == ("NONE",) and r.decision == "APPROVE"


def test_freeze_only_when_final_decline_and_a_declining_rule_freezes():
    assert evaluate(rs(rule("a", freeze=True)), L(x=1)).freeze is True
    assert evaluate(rs(rule("a", freeze=False)), L(x=1)).freeze is False
    assert evaluate(rs(rule("a", 1, decision="HOLD"), rule("b", 2, freeze=True, when=leaf("x", "eq", 9))), L(x=1)).freeze is False
    assert evaluate(rs(rule("a", 1, freeze=True), rule("b", 2, decision="HOLD")), L(x=1)).freeze is True


def test_night0_r2_rules_via_evaluator():
    from tests.fixtures.night0_rules import ATO_02_WHEN, ATO_03_WHEN

    ruleset = rs(rule("R-ATO-02", 10, ATO_02_WHEN, freeze=True, stop=True),
                 rule("R-ATO-03", 20, ATO_03_WHEN, decision="HOLD", stop=False))
    look = L(**{"f.mins_since_sim_swap": 15, "counterparty.is_new": True, "f.out_count_10m": 0,
                "f.failed_logins_45m": 2, "event.amount": 15000})
    r = evaluate(ruleset, look)
    assert (r.decision, r.matched_rules, r.reason_codes) == ("HOLD", ("R-ATO-03",), ("ACCOUNT_TAKEOVER",))


# --- facts_read -------------------------------------------------------------
def test_facts_read_defined_only_enabled_only_no_event_fields_first_seen_order():
    when = {"all": [leaf("f.out_count_10m", "gte", 1), leaf("event.amount", "gt", 5),
                    {"not": leaf("txn.hour", "lt", 3)}, leaf("f.made_up_9m", "gt", 1),
                    {"any": [leaf("f.out_count_10m", "lt", 9), leaf("account.balance", "lt", 5)]}]}
    off = rule("off", 1, leaf("f.card_30m", "gt", 0), enabled=False)
    on = rule("on", 2, when)
    later = rule("later", 3, leaf("counterparty.is_new", "eq", True))
    assert facts_read(rs(off, on, later)) == ("f.out_count_10m", "txn.hour", "account.balance", "counterparty.is_new")
    assert facts_read(rs()) == ()


# --- organizer clarification (2026-12-10): reason_codes come only from matched rules whose decision
# is the winning decision; matched_rules still lists every matched rule -----------------------------
def test_reason_codes_only_from_rules_with_the_winning_decision():
    r = evaluate(rs(rule("a", 1, decision="HOLD", reason="MULE_ACTIVITY"),
                    rule("b", 2, decision="DECLINE", reason="ACCOUNT_TAKEOVER"),
                    rule("c", 3, decision="APPROVE", reason="NONE")), L(x=1))
    assert (r.decision, r.reason_codes, r.matched_rules) == ("DECLINE", ("ACCOUNT_TAKEOVER",), ("a", "b", "c"))


def test_reason_codes_of_several_winning_rules_in_order_deduped():
    r = evaluate(rs(rule("a", 1, decision="HOLD", reason="CARD_TESTING"),
                    rule("b", 2, decision="APPROVE", reason="NONE"),
                    rule("c", 3, decision="HOLD", reason="MULE_ACTIVITY"),
                    rule("d", 4, decision="HOLD", reason="CARD_TESTING")), L(x=1))
    assert (r.decision, r.reason_codes) == ("HOLD", ("CARD_TESTING", "MULE_ACTIVITY"))
