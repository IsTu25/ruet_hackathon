"""One test per feature keyword (plan v4 #26) + engine semantics."""

import pytest

from app.compiler.keywords import FEATURES
from app.constants import BILL_PAY, CARD_TXN, LOGIN, MFS_CASHOUT, TRANSFER
from app.features import FEATURE_SPECS, compute_feature
from app.models import MISSING
from tests.fixtures.builders import ctx, ev, minutes

NOW = minutes(100)


def val(name, current, *history):
    return compute_feature(name, ctx(current, *history))


def cashout(seq, at, **kw):
    kw.setdefault("agent_id", "AG-1")
    return ev(seq, MFS_CASHOUT, at, amount=kw.pop("amount", 500), **kw)


def card(seq, at, amount=500, card_id="K-1", **kw):
    return ev(seq, CARD_TXN, at, amount=amount, card_id=card_id, **kw)


def transfer(seq, at, amount=1000, cp="A-9", **kw):
    kw.setdefault("counterparty", {"account_id": cp, "first_seen": "2026-12-01"})
    return ev(seq, TRANSFER, at, amount=amount, **kw)


def login(seq, at, success=True, device="D-1", **kw):
    return ev(seq, LOGIN, at, success=success, device_id=device, **kw)


def test_every_feature_has_a_spec():
    assert set(FEATURES) == set(FEATURE_SPECS)


def test_undefined_feature_is_missing():
    assert val("f.failed_logins_40m", login(9, NOW)) is MISSING
    assert val("f.out_count_60m", transfer(9, NOW)) is MISSING  # only out_cnt_60m exists
    assert val("f.out_sum_10m", transfer(9, NOW)) is MISSING


# --- engine semantics -------------------------------------------------------
def test_window_includes_both_ends_and_excludes_one_second_outside():
    cur = card(9, NOW)
    edge_in = card(1, NOW - minutes(5))
    edge_out = card(2, NOW - minutes(5) - 1)
    assert val("f.card_cnt_5m", cur, edge_out, edge_in) == 1
    assert val("f.card_cnt_5m", cur, edge_in, card(3, NOW)) == 2  # lower and upper end


def test_current_event_lacking_the_key_is_missing_even_for_counts():
    assert val("f.card_30m", transfer(9, NOW), card(1, NOW - 10)) is MISSING
    assert val("f.dev_fail_30m", cashout(9, NOW), login(1, NOW - 10, False)) is MISSING


def test_past_event_with_other_key_value_never_counts():
    assert val("f.card_30m", card(9, NOW), card(1, NOW - 10, card_id="K-2")) == 0


def test_key_values_of_different_type_differ():
    cur = card(9, NOW, card_id=1)
    assert val("f.card_30m", cur, card(1, NOW - 10, card_id="1"), card(2, NOW - 5, card_id=True)) == 0


def test_distinct_values_of_different_types_differ():
    hist = [cashout(1, NOW - 10, agent_id="7"), cashout(2, NOW - 9, agent_id=7),
            cashout(3, NOW - 8, agent_id=True), cashout(4, NOW - 7, agent_id="7")]
    assert val("f.agents_90m", cashout(9, NOW, agent_id="AG-1"), *hist) == 4  # "7", 7, true, current


def test_include_current_only_if_it_qualifies():
    cur = cashout(9, NOW, agent_id=...)  # no agent_id: not counted as a value
    assert val("f.agents_90m", cur, cashout(1, NOW - 10, agent_id="A")) == 1


# --- counts -----------------------------------------------------------------
def test_agents_90m_counts_current_and_window():
    hist = [cashout(1, NOW - minutes(90), agent_id="A"), cashout(2, NOW - minutes(91), agent_id="B"),
            cashout(3, NOW - 5, agent_id="A")]
    assert val("f.agents_90m", cashout(9, NOW, agent_id="C"), *hist) == 2  # A (seen twice), C (current); B is 1 s outside
    assert val("f.agents_90m", cashout(9, NOW, agent_id="C")) == 1
    assert val("f.agents_90m", transfer(9, NOW)) == 0  # TRANSFER has account_id; nothing qualifies


def test_bills_20m():
    cur = ev(9, BILL_PAY, NOW)
    hist = [ev(1, BILL_PAY, NOW - minutes(20)), ev(2, BILL_PAY, NOW - minutes(21)), cashout(3, NOW - 5)]
    assert val("f.bills_20m", cur, *hist) == 1


@pytest.mark.parametrize("name,minutes_", [("f.card_30m", 30), ("f.card_cnt_5m", 5),
                                           ("f.card_count_10m", 10), ("f.card_txn_15m", 15)])
def test_card_counts_have_their_own_windows(name, minutes_):
    hist = [card(1, NOW - minutes(minutes_)), card(2, NOW - minutes(minutes_) - 1), card(3, NOW - 1)]
    assert val(name, card(9, NOW), *hist) == 2


def test_card_max_120m_counts_current_and_is_missing_when_empty():
    hist = [card(1, NOW - minutes(120), 700), card(2, NOW - minutes(121), 9000)]
    assert val("f.card_max_120m", card(9, NOW, 300), *hist) == 700
    assert val("f.card_max_120m", card(9, NOW, 800), *hist) == 800
    assert val("f.card_max_120m", card(9, NOW, 100)) == 100


def test_card_max_30m_excludes_current_and_missing_if_none():
    hist = [card(1, NOW - minutes(30), 700), card(2, NOW - minutes(31), 9000)]
    assert val("f.card_max_30m", card(9, NOW, 99999), *hist) == 700
    assert val("f.card_max_30m", card(9, NOW)) is MISSING


def test_cash_count_60m_keyed_by_customer_not_account():
    other_acct = cashout(1, NOW - 10, account_id="A-2")  # same customer C-1
    other_cust = cashout(2, NOW - 10, customer={"id": "C-2"})
    assert val("f.cash_count_60m", cashout(9, NOW), other_acct, other_cust) == 1


def test_cash_max_45m_keyed_by_account():
    hist = [cashout(1, NOW - 10, amount=900), cashout(2, NOW - 10, amount=5000, account_id="A-2"),
            cashout(3, NOW - minutes(46), amount=8000)]
    assert val("f.cash_max_45m", cashout(9, NOW, amount=1), *hist) == 900
    assert val("f.cash_max_45m", cashout(9, NOW)) is MISSING


def test_cashouts_10m():
    hist = [cashout(1, NOW - minutes(10)), cashout(2, NOW - minutes(11)), card(3, NOW - 5)]
    assert val("f.cashouts_10m", cashout(9, NOW), *hist) == 1


def test_cp_senders_30m_counts_distinct_senders_incl_current():
    hist = [transfer(1, NOW - 10, account_id="A-2"), transfer(2, NOW - 9, account_id="A-2"),
            transfer(3, NOW - 8, account_id="A-3"), transfer(4, NOW - 7, account_id="A-4", cp="A-8"),
            transfer(5, NOW - minutes(31), account_id="A-5")]
    assert val("f.cp_senders_30m", transfer(9, NOW), *hist) == 3  # A-2, A-3, current A-1


def test_cust_amt_60m_sums_transfers_and_logins_skipping_missing_amounts():
    hist = [transfer(1, NOW - 10, 1000), login(2, NOW - 9), login(3, NOW - 8, amount=50),
            cashout(4, NOW - 7, amount=700), transfer(5, NOW - minutes(61), 9999)]
    assert val("f.cust_amt_60m", transfer(9, NOW, 5), *hist) == 1050
    assert val("f.cust_amt_60m", transfer(9, NOW, 5)) == 0


def test_dev_big_60m_amount_at_least_10000_by_device():
    hist = [transfer(1, NOW - 10, 10000, device_id="D-1"), transfer(2, NOW - 9, 9999, device_id="D-1"),
            transfer(3, NOW - 8, 20000, device_id="D-2"), cashout(4, NOW - 7, amount=50000)]
    assert val("f.dev_big_60m", transfer(9, NOW, device_id="D-1"), *hist) == 1


def test_dev_big_60m_missing_on_cashout_without_device():
    assert val("f.dev_big_60m", cashout(9, NOW), transfer(1, NOW - 5, 50000, device_id="D-1")) is MISSING


def test_dev_fail_30m_only_failed_logins_of_device():
    hist = [login(1, NOW - minutes(30), False), login(2, NOW - 10, True), login(3, NOW - 9, False, "D-2"),
            login(4, NOW - minutes(31), False)]
    assert val("f.dev_fail_30m", login(9, NOW), *hist) == 1


def test_dev_people_60m_distinct_customers_excluding_current():
    c2, c3 = {"id": "C-2"}, {"id": "C-3"}
    hist = [login(1, NOW - 10, customer=c2), transfer(2, NOW - 9, customer=c2, device_id="D-1"),
            login(3, NOW - 8, customer=c3), login(4, NOW - 7, customer=c3, device="D-2"),
            cashout(5, NOW - 6, device_id="D-1", customer={"id": "C-4"})]
    assert val("f.dev_people_60m", login(9, NOW), *hist) == 2


def test_devices_60m_distinct_devices_of_customer():
    hist = [login(1, NOW - 10, device="D-1"), login(2, NOW - 9, device="D-1"), login(3, NOW - 8, device="D-2"),
            login(4, NOW - 7, device="D-3", customer={"id": "C-2"}), login(5, NOW - minutes(61), device="D-4")]
    assert val("f.devices_60m", login(9, NOW, device="D-9"), *hist) == 2


def test_failed_25m_and_failed_logins_families():
    hist = [login(1, NOW - minutes(20), False), login(2, NOW - minutes(25), False),
            login(3, NOW - minutes(30), False), login(4, NOW - minutes(45), False),
            login(5, NOW - minutes(46), False), login(6, NOW - 10, True),
            login(7, NOW - 10, False, customer={"id": "C-2"})]
    cur = transfer(9, NOW)
    assert val("f.failed_25m", cur, *hist) == 2
    assert [val(f"f.failed_logins_{n}m", cur, *hist) for n in (20, 30, 45, 60)] == [1, 3, 4, 5]


def test_last_memo_latest_transfer_only_no_fallback():
    hist = [transfer(1, NOW - 30, memo="old"), transfer(2, NOW - 20, memo="new"), cashout(3, NOW - 10, memo="cash")]
    assert val("f.last_memo", transfer(9, NOW), *hist) == "new"
    assert val("f.last_memo", transfer(9, NOW), *hist, transfer(4, NOW - 5)) is MISSING  # latest has no memo
    assert val("f.last_memo", transfer(9, NOW), *hist, transfer(4, NOW - 5, memo=None)) is MISSING
    assert val("f.last_memo", transfer(9, NOW), *hist, transfer(4, NOW - 5, memo="")) == ""
    assert val("f.last_memo", transfer(9, NOW)) is MISSING


def test_last_out_memo_includes_cashouts():
    hist = [transfer(1, NOW - 30, memo="old"), cashout(2, NOW - 10, memo="cash"), card(3, NOW - 5, memo="x")]
    assert val("f.last_out_memo", transfer(9, NOW), *hist) == "cash"


def test_last_reset_method():
    hist = [ev(1, "PASSWORD_RESET", NOW - 20, method="SMS_OTP", device_id="D-1"),
            ev(2, "PASSWORD_RESET", NOW - 10, method="CALL_CENTER", device_id="D-1")]
    assert val("f.last_reset_method", transfer(9, NOW), *hist) == "CALL_CENTER"
    assert val("f.last_reset_method", transfer(9, NOW), *hist, ev(3, "PASSWORD_RESET", NOW - 5)) is MISSING


def test_mins_since_family_whole_minutes_rounded_down():
    cur = transfer(9, NOW)
    swap = ev(1, "SIM_SWAP", NOW - minutes(15) - 59)
    assert val("f.mins_since_sim_swap", cur, swap) == 15
    assert val("f.mins_since_sim_swap", cur) is MISSING
    assert val("f.mins_since_device_change", cur, ev(1, "DEVICE_CHANGE", NOW - minutes(3))) == 3
    assert val("f.mins_since_reset", cur, ev(1, "PASSWORD_RESET", NOW - minutes(7))) == 7


def test_mins_since_fail_and_login_use_latest_matching():
    hist = [login(1, NOW - minutes(30), False), login(2, NOW - minutes(20), True), login(3, NOW - minutes(10), False)]
    cur = transfer(9, NOW)
    assert val("f.mins_since_fail", cur, *hist) == 10
    assert val("f.mins_since_login", cur, *hist) == 20
    assert val("f.mins_since_login", cur, hist[0]) is MISSING


def test_mins_since_out_any_outgoing_kind_same_account():
    hist = [transfer(1, NOW - minutes(9)), ev(2, BILL_PAY, NOW - minutes(4), account_id="A-2"), login(3, NOW - 5)]
    assert val("f.mins_since_out", transfer(9, NOW), *hist) == 9
    assert val("f.mins_since_out", transfer(9, NOW)) is MISSING


def test_new_device_latest_device_change():
    hist = [ev(1, "DEVICE_CHANGE", NOW - 20, new_device_id="D-2"), ev(2, "DEVICE_CHANGE", NOW - 10, new_device_id="D-3")]
    assert val("f.new_device", transfer(9, NOW), *hist) == "D-3"
    assert val("f.new_device", transfer(9, NOW), *hist, ev(3, "DEVICE_CHANGE", NOW - 5)) is MISSING


def test_out_cnt_60m_all_four_kinds():
    hist = [transfer(1, NOW - minutes(60)), cashout(2, NOW - 20), card(3, NOW - 30), ev(4, BILL_PAY, NOW - 40),
            transfer(5, NOW - minutes(61)), login(6, NOW - 5)]
    assert val("f.out_cnt_60m", transfer(9, NOW), *hist) == 4


@pytest.mark.parametrize("n", [10, 15, 20, 25, 30])
def test_out_count_family(n):
    hist = [transfer(1, NOW - minutes(n)), cashout(2, NOW - minutes(n) - 1), card(3, NOW - 5),
            transfer(4, NOW - 5, account_id="A-2")]
    assert val(f"f.out_count_{n}m", transfer(9, NOW), *hist) == 2


def test_out_new_sum_90m_only_new_payee_transfers():
    hist = [transfer(1, NOW - 10, 100, counterparty={"account_id": "A-7", "first_seen": None}),
            transfer(2, NOW - 9, 200, counterparty={"account_id": "A-7"}),
            transfer(3, NOW - 8, 400, cp="A-8"),
            transfer(4, NOW - minutes(91), 800, counterparty={"account_id": "A-7", "first_seen": None})]
    assert val("f.out_new_sum_90m", transfer(9, NOW), *hist) == 300
    assert val("f.out_new_sum_90m", transfer(9, NOW)) == 0


def test_out_sum_30m_inc_counts_current():
    hist = [transfer(1, NOW - minutes(30), 100), cashout(2, NOW - 5, amount=50), card(3, NOW - minutes(31), 9)]
    assert val("f.out_sum_30m_inc", transfer(9, NOW, 7), *hist) == 157


@pytest.mark.parametrize("n", [15, 30, 60, 90])
def test_out_sum_family_excludes_current(n):
    hist = [transfer(1, NOW - minutes(n), 100), card(2, NOW - minutes(n) - 1, 5000), ev(3, BILL_PAY, NOW - 9, amount=20)]
    assert val(f"f.out_sum_{n}m", transfer(9, NOW, 7), *hist) == 120


def test_payers_60m_excludes_current_senders_include_it():
    hist = [transfer(1, NOW - 10, account_id="A-2"), transfer(2, NOW - 9, account_id="A-3"),
            transfer(3, NOW - 8, account_id="A-3"), transfer(4, NOW - minutes(61), account_id="A-4")]
    assert val("f.payers_60m", transfer(9, NOW), *hist) == 2
    assert val("f.senders_to_cp_60m", transfer(9, NOW), *hist) == 3
    assert val("f.payers_60m", transfer(9, NOW, counterparty={"account_id": "A-5"}), *hist) == 0


def test_senders_15m_window_and_current():
    hist = [transfer(1, NOW - minutes(15), account_id="A-2"), transfer(2, NOW - minutes(16), account_id="A-3")]
    assert val("f.senders_15m", transfer(9, NOW), *hist) == 2


def test_small_card_10m_amount_at_most_100():
    hist = [card(1, NOW - 10, 100), card(2, NOW - 9, 101), card(3, NOW - 8, 1), card(4, NOW - minutes(11), 5)]
    assert val("f.small_card_10m", card(9, NOW, 50), *hist) == 2


def test_tr_max_60m():
    hist = [transfer(1, NOW - 10, 700), transfer(2, NOW - 9, 900, account_id="A-2"), transfer(3, NOW - minutes(61), 9999)]
    assert val("f.tr_max_60m", transfer(9, NOW, 99999), *hist) == 700
    assert val("f.tr_max_60m", transfer(9, NOW)) is MISSING

