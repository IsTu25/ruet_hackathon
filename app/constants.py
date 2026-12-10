"""Frozen contract: event types, enums, codes and limits from the spec.

Change only after telling the other person (see docs/WORKFLOW.md).
"""

# --- Event types (Problem Statement §7.3) -----------------------------------
SESSION_START = "SESSION_START"
SESSION_END = "SESSION_END"
RULES_UPDATE = "RULES_UPDATE"
ANALYST_VERDICT = "ANALYST_VERDICT"
LOGIN = "LOGIN"
SIM_SWAP = "SIM_SWAP"
DEVICE_CHANGE = "DEVICE_CHANGE"
PASSWORD_RESET = "PASSWORD_RESET"
BENEFICIARY_ADD = "BENEFICIARY_ADD"
TRANSFER = "TRANSFER"
MFS_CASHOUT = "MFS_CASHOUT"
CARD_TXN = "CARD_TXN"
BILL_PAY = "BILL_PAY"
SALARY_CREDIT = "SALARY_CREDIT"
REMITTANCE_IN = "REMITTANCE_IN"

MONEY_IN_TYPES = frozenset({SALARY_CREDIT, REMITTANCE_IN})
MONEY_OUT_TYPES = frozenset({TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY})
MONEY_TYPES = MONEY_IN_TYPES | MONEY_OUT_TYPES
EVENT_TYPES = MONEY_TYPES | frozenset({
    SESSION_START, SESSION_END, RULES_UPDATE, ANALYST_VERDICT,
    LOGIN, SIM_SWAP, DEVICE_CHANGE, PASSWORD_RESET, BENEFICIARY_ADD,
})

# --- Enums (§7.4, §7.5) ------------------------------------------------------
INTERNAL_RAIL = "INTERNAL"
RAILS = frozenset({"NPSB", "BEFTN", "RTGS", INTERNAL_RAIL})
ENTRY_MODES = frozenset({"ONLINE", "POS"})
VERDICTS = frozenset({"FRAUD", "LEGIT"})
SEGMENTS = frozenset({"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"})
AGE_BANDS = frozenset({"18-25", "26-35", "36-45", "46-59", "60+"})

# --- Decisions and reasons (§8) ----------------------------------------------
APPROVE, HOLD, DECLINE, ACK = "APPROVE", "HOLD", "DECLINE", "ACK"
RULE_DECISIONS = frozenset({APPROVE, HOLD, DECLINE})
DECISION_SEVERITY = {APPROVE: 0, HOLD: 1, DECLINE: 2}

NONE_REASON = "NONE"
FRAUD_REASONS = frozenset({
    "ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM",
    "CARD_TESTING", "DORMANT_REACTIVATION",
})
RULE_REASONS = FRAUD_REASONS | {NONE_REASON}
ACCOUNT_FROZEN = "ACCOUNT_FROZEN"
INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
HOLD_CAPACITY_EXCEEDED = "HOLD_CAPACITY_EXCEEDED"

# --- Error codes (§8.4) ------------------------------------------------------
MALFORMED_JSON = "MALFORMED_JSON"
MISSING_FIELD = "MISSING_FIELD"
INVALID_FIELD = "INVALID_FIELD"
UNKNOWN_TYPE = "UNKNOWN_TYPE"
UNKNOWN_SESSION = "UNKNOWN_SESSION"
UNKNOWN_ACCOUNT = "UNKNOWN_ACCOUNT"
PAYLOAD_MISMATCH = "PAYLOAD_MISMATCH"
STALE_SEQ = "STALE_SEQ"
COMPILATION_FAILED = "COMPILATION_FAILED"

# --- Operators (Rule Language §1.4) ------------------------------------------
OPERATORS = frozenset({
    "eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing",
})
MAX_NESTING = 5

# --- Limits ------------------------------------------------------------------
REQUEST_TIMEOUT_S = 8.0
COMPILE_TIMEOUT_S = 5.0
# Checked live 2026-12-10 19:45: gemini-2.5-flash is 404 for this key; 3.5-flash answers in ~0.8 s;
# flash-lite-latest answers in ~1.4 s but only without thinkingConfig (see gemini._body_for).
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
FALLBACK_GEMINI_MODEL = "gemini-flash-lite-latest"


def ack_body() -> dict:
    """The fixed response for every non-money event (§8.2)."""
    return {"decision": ACK, "reason_codes": [NONE_REASON], "matched_rules": [], "actions": []}
