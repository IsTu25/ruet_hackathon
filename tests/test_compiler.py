"""Compiler: regex outcome, validator, cross-check, caching/fallback, never-raises (plan v4 #21-24)."""

import json
import os

import pytest

from app.compiler.compiler import GeminiRuleCompiler
from app.compiler.gemini import GeminiError
from app.compiler.keywords import DEFINED_FACTS, FEATURES, BUILT_INS, EVENT_FIELDS
from app.compiler.outcome import Outcome, parse_outcome
from app.compiler.prompt import build_system_prompt, build_user_prompt
from app.compiler.validate import InvalidCondition, cross_check, validate_condition
from tests.fixtures.night0_rules import ATO_02_WHEN, ATO_03_WHEN

R1_TEXT = ("If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have "
           "never paid before, and on top of both of those either the amount is 50000 Taka or more or the account "
           "has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) "
           "in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and "
           "don't check any further rules.")
R2_ATO02_TEXT = ("Decline it as an account takeover and freeze the account when three things come together: the "
                 "customer's latest SIM swap was 60 minutes ago or less, it's a transfer to a payee this customer has "
                 "never paid before, and either the amount is at least 50000 Taka or this account already made at "
                 "least 1 outgoing payment (a transfer, MFS cash-out, card payment or bill payment) in the 10 "
                 "minutes before this one. Once that matches, don't check any further rules.")
R2_ATO03_TEXT = ("If the customer has failed to log in 2 or more times in the 45 minutes before this event, and "
                 "their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, "
                 "and keep checking the rest.")


def leaf(fact, op, value=None):
    return {"fact": fact, "op": op, "value": value}


# --- outcome (regex) --------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    (R1_TEXT, Outcome("DECLINE", "ACCOUNT_TAKEOVER", True, True)),
    (R2_ATO02_TEXT, Outcome("DECLINE", "ACCOUNT_TAKEOVER", True, True)),
    (R2_ATO03_TEXT, Outcome("HOLD", "ACCOUNT_TAKEOVER", False, False)),
    ("When X, approve it with no fraud reason, and keep checking the rest.", Outcome("APPROVE", "NONE", False, False)),
    ("Hold it as mule activity and don’t check any further rules, when X.", Outcome("HOLD", "MULE_ACTIVITY", False, True)),
    ("Decline it as a social engineering scam, and keep checking the rest. X holds.", Outcome("DECLINE", "SOCIAL_ENGINEERING_SCAM", False, False)),
    ("When X: decline it as card testing and freeze the account, and don't check any further rules.", Outcome("DECLINE", "CARD_TESTING", True, True)),
    ("Decline it as a dormant reactivation, freeze the account, and keep checking the rest.", Outcome("DECLINE", "DORMANT_REACTIVATION", True, False)),
])
def test_outcome_phrasings(text, expected):
    assert parse_outcome(text) == expected


def test_outcome_ignores_quoted_open_text():
    text = 'If the memo contains any of these, ignoring case: "hold it", "decline it as mule activity", approve it with no fraud reason, and keep checking the rest.'
    assert parse_outcome(text) == Outcome("APPROVE", "NONE", False, False)


def test_outcome_freeze_only_on_decline_and_none_without_decision():
    assert parse_outcome("Hold it, and freeze the account, and keep checking the rest.").freeze is False
    assert parse_outcome("Nothing is said about it.") is None


def test_outcome_stop_defaults_to_false():
    assert parse_outcome("Hold it as card testing.").stop is False


# --- validator --------------------------------------------------------------
def test_validator_accepts_night0_conditions():
    assert validate_condition(ATO_02_WHEN) == ATO_02_WHEN
    assert validate_condition(ATO_03_WHEN) == ATO_03_WHEN


@pytest.mark.parametrize("bad", [
    "text", [], {"fact": "x", "op": "like", "value": 1}, {"fact": "x", "op": "gt", "value": "5"},
    {"fact": "x", "op": "gt", "value": True}, {"fact": "x", "op": "gt", "value": 1.5},
    {"fact": "x", "op": "in", "value": 5}, {"fact": "x", "op": "contains_any", "value": [1]},
    {"fact": "x", "op": "eq", "value": [1]}, {"fact": "", "op": "eq", "value": 1},
    {"fact": "has space", "op": "eq", "value": 1}, {"op": "eq", "value": 1},
    {"all": {"fact": "x"}}, {"not": 3},
])
def test_validator_rejects_malformed(bad):
    with pytest.raises(InvalidCondition):
        validate_condition(bad)


def test_validator_nesting_limit():
    cond = leaf("f.a", "eq", 1)
    for _ in range(5):
        cond = {"not": cond}
    validate_condition(cond)
    with pytest.raises(InvalidCondition):
        validate_condition({"all": [cond]})


def test_validator_is_missing_ignores_value_and_empty_groups_ok():
    assert validate_condition(leaf("x.y", "is_missing", 7))["value"] is None
    assert validate_condition({"all": []}) == {"all": []}
    assert validate_condition({"any": []}) == {"any": []}


# --- cross-check ------------------------------------------------------------
def test_cross_check_accepts_the_night0_texts():
    assert cross_check(R1_TEXT, ATO_02_WHEN) is None
    assert cross_check(R2_ATO02_TEXT, ATO_02_WHEN) is None
    assert cross_check(R2_ATO03_TEXT, ATO_03_WHEN) is None


def test_cross_check_number_missing_from_condition():
    cond = {"all": [leaf("f.mins_since_sim_swap", "lte", 60), leaf("counterparty.is_new", "eq", True)]}
    assert cross_check(R1_TEXT, cond) is not None  # 50000, 10, 1 missing


def test_cross_check_extra_number_in_condition():
    cond = {"all": ATO_03_WHEN["all"] + [leaf("event.amount", "gte", 5000)]}
    assert "5000" in cross_check(R2_ATO03_TEXT, cond)


def test_cross_check_wrong_window_in_fact_name():
    cond = {"all": [leaf("f.failed_logins_30m", "gte", 2), leaf("f.mins_since_sim_swap", "lte", 60)]}
    assert cross_check(R2_ATO03_TEXT, cond) is not None


def test_cross_check_number_inside_fact_name_satisfies_text_number():
    text = "If the account made 3 or more outgoing payments in the 15 minutes before, hold it with no fraud reason, and keep checking the rest."
    assert cross_check(text, leaf("f.out_count_15m", "gte", 3)) is None
    assert cross_check(text, leaf("f.out_count_10m", "gte", 3)) is not None


def test_cross_check_quoted_string_must_be_a_value():
    text = 'If the memo contains any of these, ignoring case: "Cash", "বিকাশ", decline it with no fraud reason, and keep checking the rest.'
    good = leaf("event.memo", "contains_any", ["Cash", "বিকাশ"])
    assert cross_check(text, good) is None
    assert cross_check(text, leaf("event.memo", "contains_any", ["Cash"])) is not None
    assert cross_check(text, leaf("event.memo", "contains_any", ["cash", "বিকাশ"])) is not None


def test_cross_check_numbers_inside_quotes_are_strings_not_numbers():
    text = 'If the memo is equal to the string "7000", approve it with no fraud reason, and keep checking the rest.'
    assert cross_check(text, leaf("event.memo", "eq", "7000")) is None


def test_cross_check_negative_numbers_and_age_bands():
    text = "If the customer is aged 60 or more and the balance is no more than -5, approve it with no fraud reason, and keep checking the rest."
    cond = {"all": [leaf("event.customer.age_band", "eq", "60+"), leaf("account.balance", "lte", -5)]}
    assert cross_check(text, cond) is None
    cond["all"][1]["value"] = 5
    assert cross_check(text, cond) is not None


def test_cross_check_implicit_numbers_of_keywords():
    text = ("If this device made 2 or more transfers or MFS cash-outs of at least 10000 Taka in the 60 minutes before, "
            "hold it as mule activity, and keep checking the rest.")
    assert cross_check(text, leaf("f.dev_big_60m", "gte", 2)) is None
    text = ("If this card made 3 or more card payments of 100 Taka or less in the 10 minutes before, hold it as "
            "card testing, and keep checking the rest.")
    assert cross_check(text, leaf("f.small_card_10m", "gte", 3)) is None


def test_cross_check_undefined_window_keeps_literal_name():
    text = "If the customer failed to log in 3 or more times in the 40 minutes before, hold it as account takeover, and keep checking the rest."
    assert cross_check(text, leaf("f.failed_logins_40m", "gte", 3)) is None
    assert cross_check(text, leaf("f.failed_logins_45m", "gte", 3)) is not None


# --- prompt -----------------------------------------------------------------
def test_prompt_lists_every_keyword():
    prompt = build_system_prompt()
    for kw in (*EVENT_FIELDS, *BUILT_INS, *FEATURES):
        assert kw in prompt, kw
    assert "f.failed_logins_40m" in prompt and "Translate literally" in prompt
    assert DEFINED_FACTS  # sanity


def test_user_prompt_is_json_of_rules():
    out = build_user_prompt([{"id": "a", "text": "টাকা"}])
    assert '"id": "a"' in out and "টাকা" in out


# --- compiler ---------------------------------------------------------------
def fresh(client=None):
    """A compiler without the built-in Night 0 seed, so Gemini is really exercised."""
    compiler = GeminiRuleCompiler(client)
    compiler._cache.clear()
    return compiler


class FakeClient:
    """Answers each call from a queue of callables/strings; records calls."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    async def generate_json(self, system, user, timeout_s):
        self.calls.append(json.loads(user[user.index("["):]))
        answer = self.answers.pop(0) if self.answers else GeminiError("no more answers")
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)


def ruleset(*rules, version="R-2", default=("APPROVE", "NONE")):
    return {"version": version, "default": {"decision": default[0], "reason": default[1]}, "rules": list(rules)}


def raw(id, text, priority=10, enabled=True):
    return {"id": id, "priority": priority, "enabled": enabled, "text": text}


NIGHT0_ANSWER = [{"id": "R-ATO-02", "when": ATO_02_WHEN}, {"id": "R-ATO-03", "when": ATO_03_WHEN}]
NIGHT0_RULESET = ruleset(raw("R-ATO-02", R2_ATO02_TEXT), raw("R-ATO-03", R2_ATO03_TEXT, 20))


async def test_night0_r2_compiles_to_documented_rules():
    result = await fresh(FakeClient(NIGHT0_ANSWER)).compile(NIGHT0_RULESET)
    a, b = result.rules
    assert (a.id, a.priority, a.when, a.decision, a.reason, a.freeze, a.stop) == \
        ("R-ATO-02", 10, ATO_02_WHEN, "DECLINE", "ACCOUNT_TAKEOVER", True, True)
    assert (b.id, b.when, b.decision, b.reason, b.freeze, b.stop) == \
        ("R-ATO-03", ATO_03_WHEN, "HOLD", "ACCOUNT_TAKEOVER", False, False)
    assert (result.version, result.default_decision, result.default_reason) == ("R-2", "APPROVE", "NONE")


async def test_outcome_comes_from_regex_even_if_gemini_disagrees():
    answer = [{"id": "R-ATO-03", "when": ATO_03_WHEN, "then": {"decision": "DECLINE", "freeze": True}, "stop": True}]
    result = await fresh(FakeClient(answer)).compile(ruleset(raw("R-ATO-03", R2_ATO03_TEXT)))
    rule = result.rules[0]
    assert (rule.decision, rule.freeze, rule.stop) == ("HOLD", False, False)


async def test_cache_hit_makes_no_gemini_call():
    client = FakeClient(NIGHT0_ANSWER)
    compiler = fresh(client)
    await compiler.compile(NIGHT0_RULESET)
    again = await compiler.compile(ruleset(raw("R-NEW-ID", R2_ATO03_TEXT, 5), version="R-3"))
    assert len(client.calls) == 1
    assert again.rules[0].id == "R-NEW-ID" and again.rules[0].when == ATO_03_WHEN


async def test_only_uncached_enabled_rules_are_sent_in_one_call():
    client = FakeClient([{"id": "R-ATO-03", "when": ATO_03_WHEN}])
    compiler = fresh(client)
    compiler._cache[R2_ATO02_TEXT] = {"when": ATO_02_WHEN}
    off = raw("R-OFF", "Decline it as mule activity, and keep checking the rest.", 30, enabled=False)
    result = await compiler.compile(ruleset(raw("R-ATO-02", R2_ATO02_TEXT), raw("R-ATO-03", R2_ATO03_TEXT, 20), off))
    assert client.calls == [[{"id": "R-ATO-03", "text": R2_ATO03_TEXT}]]
    off_rule = next(r for r in result.rules if r.id == "R-OFF")
    assert off_rule.enabled is False and len(result.rules) == 3


async def test_disabled_only_ruleset_makes_no_call():
    client = FakeClient()
    result = await fresh(client).compile(ruleset(raw("R", R2_ATO03_TEXT, enabled=False)))
    assert client.calls == [] and result.active_rules() == ()


async def test_invalid_batch_member_is_retried_per_rule():
    bad = [{"id": "R-ATO-02", "when": ATO_02_WHEN}, {"id": "R-ATO-03", "when": {"fact": "f.failed_logins_30m", "op": "gte", "value": 2}}]
    retry = [{"id": "R-ATO-03", "when": ATO_03_WHEN}]
    client = FakeClient(bad, retry)
    result = await fresh(client).compile(NIGHT0_RULESET)
    assert [r.id for r in result.rules] == ["R-ATO-02", "R-ATO-03"]
    assert result.rules[1].when == ATO_03_WHEN
    assert client.calls[1] == [{"id": "R-ATO-03", "text": R2_ATO03_TEXT}]


async def test_batch_error_falls_back_to_per_rule_calls():
    client = FakeClient(GeminiError("429"), [{"id": "R-ATO-02", "when": ATO_02_WHEN}], [{"id": "R-ATO-03", "when": ATO_03_WHEN}])
    result = await fresh(client).compile(NIGHT0_RULESET)
    assert len(result.rules) == 2 and len(client.calls) == 3


async def test_rule_failing_every_attempt_is_dropped_but_others_survive():
    wrong = {"fact": "f.failed_logins_30m", "op": "gte", "value": 2}
    client = FakeClient([{"id": "R-ATO-02", "when": ATO_02_WHEN}, {"id": "R-ATO-03", "when": wrong}],
                        [{"id": "R-ATO-03", "when": wrong}])
    result = await fresh(client).compile(NIGHT0_RULESET)
    assert [r.id for r in result.rules] == ["R-ATO-02"]


async def test_gemini_down_still_returns_version_default_and_no_rules():
    client = FakeClient(*([GeminiError("503")] * 5))
    result = await fresh(client).compile(ruleset(raw("A", R2_ATO03_TEXT), version="R-9", default=("HOLD", "MULE_ACTIVITY")))
    assert (result.version, result.default_decision, result.default_reason, result.rules) == ("R-9", "HOLD", "MULE_ACTIVITY", ())


async def test_garbage_json_and_missing_key_never_raise():
    for answer in ("not json", "[1,2]", "{}", "null"):
        result = await fresh(FakeClient(answer, answer)).compile(ruleset(raw("A", R2_ATO03_TEXT)))
        assert result.rules == () and result.version == "R-2"
    no_key = GeminiRuleCompiler.__new__(GeminiRuleCompiler)  # constructor skipped: any attribute error is caught
    assert (await no_key.compile(ruleset(raw("A", R2_ATO03_TEXT)))).rules == ()


async def test_malformed_ruleset_never_raises():
    compiler = fresh(FakeClient())
    assert (await compiler.compile({})).default_decision == "APPROVE"
    assert (await compiler.compile({"version": "v", "rules": "oops", "default": 5})).rules == ()
    assert (await compiler.compile({"rules": [None, {"id": 1}]})).rules == ()


async def test_timeout_drops_unfinished_rules(monkeypatch):
    import asyncio

    import app.compiler.compiler as module

    class Slow:
        async def generate_json(self, *a, **k):
            await asyncio.sleep(5)

    monkeypatch.setattr(module, "COMPILE_TIMEOUT_S", 0.05)
    result = await fresh(Slow()).compile(NIGHT0_RULESET)
    assert result.rules == () and result.version == "R-2"


async def test_text_without_decision_is_dropped_without_a_call():
    client = FakeClient()
    result = await fresh(client).compile(ruleset(raw("A", "Something odd with no outcome.")))
    assert result.rules == () and client.calls == []


async def test_alternative_response_shapes_are_accepted():
    for answer in ({"rules": NIGHT0_ANSWER}, {"R-ATO-02": ATO_02_WHEN, "R-ATO-03": {"when": ATO_03_WHEN}},
                   "```json\n" + json.dumps(NIGHT0_ANSWER) + "\n```"):
        result = await fresh(FakeClient(answer)).compile(NIGHT0_RULESET)
        assert len(result.rules) == 2


async def test_rule_mentioning_undefined_keyword_keeps_literal_missing_fact():
    text = "If the customer failed to log in 40 or more times, hold it as account takeover, and keep checking the rest."
    answer = [{"id": "R", "when": leaf("f.failed_logins_40m", "gte", 40)}]
    result = await fresh(FakeClient(answer)).compile(ruleset(raw("R", text)))
    assert result.rules[0].when["fact"] == "f.failed_logins_40m"


@pytest.mark.skipif(not os.environ.get("GEMINI_API_KEY"), reason="needs GEMINI_API_KEY (live Gemini)")
async def test_live_night0_texts_compile_to_documented_json():
    result = await fresh().compile(ruleset(raw("R-ATO-02", R1_TEXT)))
    assert result.rules and result.rules[0].when == ATO_02_WHEN
    result = await fresh().compile(NIGHT0_RULESET)
    assert [r.when for r in result.rules] == [ATO_02_WHEN, ATO_03_WHEN]


async def test_night0_end_to_end_without_http(night0):
    """compile -> facts -> evaluate -> facts_read reproduces Night 0 seq 6 (the part Person B owns)."""
    from app.evaluator import evaluate, facts_read
    from app.facts import make_lookup, to_json
    from app.models import FactContext, StoredEvent
    from app.timeutil import parse_ts

    events = sorted((d["event"] for d in night0["deliveries"]), key=lambda e: e["seq"])
    stored = [StoredEvent(e["seq"], e["type"], parse_ts(e["ts"]), e) for e in events]
    ruleset_ = await fresh(FakeClient(NIGHT0_ANSWER)).compile(events[4]["rules"])
    seq6 = stored[5]
    lookup = make_lookup(FactContext(seq6, tuple(stored[:5]), 80000))
    result = evaluate(ruleset_, lookup)
    expected = next(d for d in night0["deliveries"] if d["event"]["seq"] == 6)["body"]
    assert (result.decision, list(result.reason_codes), list(result.matched_rules)) == \
        (expected["decision"], expected["reason_codes"], expected["matched_rules"])
    assert result.freeze is False
    assert {n: to_json(lookup(n)) for n in facts_read(ruleset_)} == expected["facts"]


@pytest.mark.skipif(not os.environ.get("GEMINI_API_KEY"), reason="needs GEMINI_API_KEY (live Gemini)")
async def test_live_paraphrases_map_to_the_right_keywords():
    texts = [
        ('If the memo contains any of these, ignoring case: "urgent", "জরুরি", and the amount is more than 20000 Taka, '
         "decline it as a social engineering scam, and don't check any further rules."),
        "If the customer failed to log in 3 or more times in the 40 minutes before this event, hold it as an account takeover, and keep checking the rest.",
        "When this card already made at least 3 card payments in the 5 minutes before this one, decline it as card testing, freeze the account, and don't check any further rules.",
    ]
    rules = [raw(f"R{i}", t, i) for i, t in enumerate(texts)]
    result = await fresh().compile(ruleset(*rules))
    by_id = {r.id: json.dumps(r.when, ensure_ascii=False) for r in result.rules}
    assert len(by_id) == 3
    assert "event.memo" in by_id["R0"] and "জরুরি" in by_id["R0"] and '"gt"' in by_id["R0"]
    assert "f.failed_logins_40m" in by_id["R1"]  # undefined window is not rounded to 45
    assert "f.card_cnt_5m" in by_id["R2"]


async def test_single_object_reply_for_a_retry_is_accepted():
    answer = {"id": "R-ATO-03", "when": ATO_03_WHEN}
    result = await fresh(FakeClient(answer)).compile(ruleset(raw("R-ATO-03", R2_ATO03_TEXT)))
    assert result.rules[0].when == ATO_03_WHEN


def test_implicit_number_only_excused_for_its_own_keyword():
    text = "If the customer failed to log in 2 or more times in the 45 minutes before, hold it as account takeover, and keep checking the rest."
    cond = {"all": [leaf("f.failed_logins_45m", "gte", 2), leaf("event.amount", "lte", 100)]}
    assert cross_check(text, cond) is not None


async def test_seeded_night0_texts_need_no_gemini_call():
    client = FakeClient()
    result = await GeminiRuleCompiler(client).compile(NIGHT0_RULESET)
    assert client.calls == [] and [r.when for r in result.rules] == [ATO_02_WHEN, ATO_03_WHEN]
    first = await GeminiRuleCompiler(client).compile(ruleset(raw("R-ATO-02", R1_TEXT)))
    assert client.calls == [] and first.rules[0].when == ATO_02_WHEN


def test_every_seed_agrees_with_its_own_text():
    from app.compiler.seed import SEED_RULES

    for text, when in SEED_RULES.items():
        assert validate_condition(when) == when and cross_check(text, when) is None
        assert parse_outcome(text) is not None


async def test_concurrent_nights_with_the_same_new_text_share_one_call():
    import asyncio

    text = "If the customer failed to log in 3 or more times in the 20 minutes before this event, hold it as an account takeover, and keep checking the rest."
    answer = [{"id": "R", "when": leaf("f.failed_logins_20m", "gte", 3)}]

    class Slow(FakeClient):
        async def generate_json(self, *a):
            await asyncio.sleep(0.1)
            return await super().generate_json(*a)

    client = Slow(answer)
    compiler = fresh(client)
    results = await asyncio.gather(*(compiler.compile(ruleset(raw("R", text))) for _ in range(5)))
    assert len(client.calls) == 1
    assert all(r.rules and r.rules[0].when["fact"] == "f.failed_logins_20m" for r in results)
