"""Every keyword of Rule Language §2 (complete). Used by the prompt, the validator and facts_read."""

EVENT_FIELDS = (
    "event.type", "event.amount", "event.account_id",
    "event.customer.id", "event.customer.segment", "event.customer.age_band",
    "event.customer.account_age_days", "event.customer.last_active_days",
    "event.customer.avg_monthly_out", "event.customer.home_geo",
    "event.geo", "event.device_id", "event.rail", "event.memo",
    "event.counterparty.account_id", "event.counterparty.bank",
    "event.counterparty.name", "event.counterparty.first_seen",
    "event.agent_id", "event.card_id",
    "event.merchant.id", "event.merchant.category", "event.merchant.country",
    "event.entry_mode", "event.biller_category", "event.source", "event.source_country",
    "event.success", "event.old_device_id", "event.new_device_id", "event.method",
    "event.beneficiary.account_id", "event.beneficiary.bank", "event.beneficiary.name",
    "event.ref_seq", "event.verdict",
)

BUILT_INS = (
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days",
    "counterparty.confirmed_fraud", "counterparty.mins_since_beneficiary_add",
)

_FIXED_FEATURES = (
    "agents_90m", "bills_20m", "card_30m", "card_cnt_5m", "card_count_10m",
    "card_max_120m", "card_max_30m", "card_txn_15m", "cash_count_60m", "cash_max_45m",
    "cashouts_10m", "cp_senders_30m", "cust_amt_60m", "dev_big_60m", "dev_fail_30m",
    "dev_people_60m", "devices_60m", "failed_25m", "last_memo", "last_out_memo",
    "last_reset_method", "mins_since_device_change", "mins_since_fail", "mins_since_login",
    "mins_since_out", "mins_since_reset", "mins_since_sim_swap", "new_device",
    "out_cnt_60m", "out_new_sum_90m", "out_sum_30m_inc", "payers_60m", "senders_15m",
    "senders_to_cp_60m", "small_card_10m", "tr_max_60m",
)
_FAMILIES = {
    "failed_logins_{N}m": (20, 30, 45, 60),
    "out_count_{N}m": (10, 15, 20, 25, 30),
    "out_sum_{N}m": (15, 30, 60, 90),
}

FEATURES = tuple(f"f.{name}" for name in _FIXED_FEATURES) + tuple(
    "f." + pattern.replace("{N}", str(n)) for pattern, ns in _FAMILIES.items() for n in ns
)

DEFINED_FACTS = frozenset(BUILT_INS) | frozenset(FEATURES)   # echoed in "facts" when read


def is_event_field(name: str) -> bool:
    return name.startswith("event.") and len(name) > len("event.")


def is_defined(name: str) -> bool:
    """True for anything the table defines; everything else reads as missing."""
    return name in DEFINED_FACTS or is_event_field(name)
