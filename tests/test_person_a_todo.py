"""Person A test backlog. Turn each skip into real tests (TDD: red first) in its own module file
(test_validation.py, test_sequencer.py, test_ledger.py, test_pipeline.py), then delete the line."""

import pytest

TODO = [
    # validation (§8.4)
    "missing envelope field -> MISSING_FIELD (missing type is not UNKNOWN_TYPE)",
    "unknown type -> UNKNOWN_TYPE",
    "amount 0 / -5 / 15000.0 / true / '15000' -> INVALID_FIELD",
    "unknown rail / entry_mode / verdict / segment / age_band -> INVALID_FIELD",
    "bad ts or received_at format -> INVALID_FIELD",
    "memo absent or null is fine; counterparty.first_seen null is fine, absent -> MISSING_FIELD",
    "no SESSION_START -> UNKNOWN_SESSION",
    "money account_id not in config / INTERNAL counterparty not in config -> UNKNOWN_ACCOUNT",
    "400 does not consume the seq",
    # sequencer
    "Night 0 ooo wave [4, 3] -> both ACK, history in seq order",
    "duplicate same payload -> identical stored response",
    "duplicate different payload -> 409 PAYLOAD_MISMATCH",
    "duplicate of a buffered / in-flight seq -> same future",
    "missing seq -> after gap_timeout_ms the later seq is processed; late copy -> 409 STALE_SEQ",
    "two consecutive lost seqs are given up in one timeout",
    "a received seq still processing is never given up",
    "two sessions run concurrently without sharing state",
    "handler raises on seq N -> N answered with JSON error, N+1.. still processed (v4 #25)",
    # ledger + pipeline (§10)
    "money in credits even a frozen account -> APPROVE [NONE]",
    "frozen account -> DECLINE [ACCOUNT_FROZEN], matched_rules []",
    "available < amount -> DECLINE [INSUFFICIENT_FUNDS]",
    "HOLD reserves amount; balance_after lowered",
    "HOLD over hourly capacity -> APPROVE [HOLD_CAPACITY_EXCEEDED], matched_rules kept",
    "final DECLINE with freeze rule -> FREEZE action, later money-out declined",
    "verdict FRAUD on open hold releases; LEGIT captures (+ INTERNAL credit)",
    "verdict FRAUD on a TRANSFER marks payee confirmed_fraud",
    "approved INTERNAL transfer credits receiver immediately",
    "SESSION_START / RULES_UPDATE always 200 ACK, even when compiler drops every rule (v4 #21)",
]


@pytest.mark.skip(reason="TODO(A)")
@pytest.mark.parametrize("case", TODO)
def test_person_a_backlog(case):
    pass
