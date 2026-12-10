"""Person B test backlog. Turn each skip into real tests (TDD: red first) in its own module file
(test_features.py, test_facts.py, test_evaluator.py, test_compiler.py), then delete the line."""

import pytest

TODO = [
    # features
    "every keywords.FEATURES item has a FEATURE_SPECS entry",
    "window both ends included; 1 s outside excluded",
    "include_current features (agents_90m, card_max_120m, cp_senders_30m, out_sum_30m_inc, "
    "senders_15m, senders_to_cp_60m) count the current event",
    "current event lacks the key -> MISSING even for counts (f.card_30m on TRANSFER)",
    "distinct: values of different types differ",
    "latest_field: latest event without the field -> MISSING, no fallback to older",
    "Night 0 seq 6: mins_since_sim_swap=15, out_count_10m=0, failed_logins_45m=2",
    # facts
    "event.<path>: null -> MISSING, '' present",
    "account.balance / txn.hour / txn.geo_is_home / txn.amount_pct_of_monthly_avg",
    "counterparty.is_new, first_seen_days (Dhaka days), confirmed_fraud false not null",
    "counterparty.mins_since_beneficiary_add: same customer, same account, latest",
    "undefined keyword -> MISSING",
    # evaluator
    "eq/neq/gt/gte/lt/lte/in/not_in/contains_any/is_missing truth tables",
    "missing or wrong type -> False incl. neq/not_in; not() flips it",
    "bool never equals number; contains_any NFC + lower; '' element matches any string",
    "empty all -> True, empty any -> False",
    "priority then id order; stop only when the stop rule matches",
    "multi-match: most severe decision, reasons in order, deduped, NONE dropped",
    "no match -> default decision + [default.reason]",
    "facts_read: defined built-ins/features of enabled rules only, no event.*",
    "one test per keywords.FEATURES item against the PDF row (v4 #26)",
    # compiler
    "Night 0 R-1 and R-2 texts compile to the documented JSON (live, skipped without key)",
    "regex outcome: every decision/reason/freeze/stop phrasing of §1.7, outcome first or last (v4 #22)",
    "cross-check: number missing/extra, number inside fact name, quoted string missing -> reject (v4 #23)",
    "validator rejects unknown op / bad value type / nesting > 5",
    "undefined window keeps literal name (f.failed_logins_40m)",
    "cache hit makes no Gemini call; disabled rules not sent; batch then per-rule fallback (v4 #24)",
    "Gemini error / timeout -> rule dropped, compile() still returns new version + default (v4 #21)",
]


@pytest.mark.skip(reason="TODO(B)")
@pytest.mark.parametrize("case", TODO)
def test_person_b_backlog(case):
    pass
