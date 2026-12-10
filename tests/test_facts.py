"""Built-in facts, event.* lookup, and the Night 0 seq 6 integration check."""

import json

from app.facts import make_lookup, to_json
from app.models import MISSING, StoredEvent
from app.timeutil import parse_ts
from tests.fixtures.builders import ctx, ev, minutes

NOW = minutes(50)


def transfer(seq=9, at=NOW, **kw):
    kw.setdefault("amount", 60000)
    kw.setdefault("counterparty", {"account_id": "A-9", "first_seen": None})
    kw.setdefault("geo", "Dhaka")
    return ev(seq, "TRANSFER", at, **kw)


def look(event, *history, **kw):
    return make_lookup(ctx(event, *history, **kw))


def test_event_path_null_is_missing_but_empty_string_present():
    look_ = look(transfer(memo=None, geo=""))
    assert look_("event.memo") is MISSING
    assert look_("event.geo") == ""
    assert look_("event.nothing") is MISSING
    assert look_("event.customer.segment") == "SALARIED"
    assert look_("event.counterparty.first_seen") is MISSING
    assert look_("event.customer") is MISSING  # objects are not addressable


def test_event_type_and_amount():
    look_ = look(transfer())
    assert look_("event.type") == "TRANSFER"
    assert look_("event.amount") == 60000


def test_undefined_keywords_are_missing():
    look_ = look(transfer())
    assert look_("f.risk_score") is MISSING
    assert look_("account.risk") is MISSING
    assert look_("") is MISSING


def test_lookup_is_memoised(monkeypatch):
    import app.facts as facts

    calls = []
    monkeypatch.setattr(facts, "compute_feature", lambda name, c: calls.append(name) or 7)
    look_ = make_lookup(ctx(transfer()))
    assert look_("f.out_cnt_60m") == look_("f.out_cnt_60m") == 7
    assert calls == ["f.out_cnt_60m"]


def test_account_balance_txn_hour_money_out_only():
    event = transfer(at=minutes(40))  # 22:30 + 40 min = 23:10
    assert look(event, balance=1234)("account.balance") == 1234
    assert look(event, balance=1234)("txn.hour") == 23
    salary = ev(9, "SALARY_CREDIT", amount=5)
    assert look(salary, balance=10)("account.balance") is MISSING
    assert look(salary)("txn.hour") is MISSING
    assert look(event)("account.balance") is MISSING  # no balance supplied


def test_txn_hour_is_the_dhaka_clock_hour():
    late = ev(9, "CARD_TXN", minutes(90), amount=1, card_id="K")  # 00:00 next day
    assert look(late)("txn.hour") == 0


def test_geo_is_home():
    assert look(transfer(geo="Rajshahi"))("txn.geo_is_home") is True
    assert look(transfer(geo="Dhaka"))("txn.geo_is_home") is False
    assert look(transfer(geo="rajshahi"))("txn.geo_is_home") is False
    assert look(ev(9, "CARD_TXN", amount=1, card_id="K"))("txn.geo_is_home") is MISSING
    assert look(ev(9, "LOGIN", geo="Rajshahi", success=True))("txn.geo_is_home") is MISSING


def test_amount_pct_of_monthly_avg_floors_and_guards_zero():
    assert look(transfer(amount=1000))("txn.amount_pct_of_monthly_avg") == 3  # 100000 // 30000
    zero = {"id": "C-1", "avg_monthly_out": 0, "home_geo": "x"}
    assert look(transfer(amount=7, customer=zero))("txn.amount_pct_of_monthly_avg") == 700
    assert look(ev(9, "SALARY_CREDIT", amount=5))("txn.amount_pct_of_monthly_avg") is MISSING


def test_counterparty_is_new_and_first_seen_days_in_dhaka_days():
    new = look(transfer())
    assert new("counterparty.is_new") is True
    assert new("counterparty.first_seen_days") is MISSING
    old = look(transfer(counterparty={"account_id": "A-9", "first_seen": "2026-12-08"}))
    assert old("counterparty.is_new") is False
    assert old("counterparty.first_seen_days") == 2
    same_day = look(transfer(counterparty={"account_id": "A-9", "first_seen": "2026-12-10"}))
    assert same_day("counterparty.first_seen_days") == 0
    # 22:30 UTC-evening in Dhaka is the next UTC day, but Dhaka calendar days are used
    after_midnight = look(transfer(at=minutes(100), counterparty={"account_id": "A-9", "first_seen": "2026-12-10"}))
    assert after_midnight("counterparty.first_seen_days") == 1


def test_counterparty_facts_only_on_transfers():
    card = look(ev(9, "CARD_TXN", amount=1, card_id="K"))
    for name in ("counterparty.is_new", "counterparty.first_seen_days",
                 "counterparty.confirmed_fraud", "counterparty.mins_since_beneficiary_add"):
        assert card(name) is MISSING


def test_confirmed_fraud_is_false_not_null_on_transfers():
    assert look(transfer())("counterparty.confirmed_fraud") is False
    assert look(transfer(), fraud=frozenset({"A-9"}))("counterparty.confirmed_fraud") is True
    assert look(transfer(), fraud=frozenset({"A-1"}))("counterparty.confirmed_fraud") is False


def test_mins_since_beneficiary_add_same_customer_same_account_latest():
    def add(seq, at, acct="A-9", cust="C-1"):
        return ev(seq, "BENEFICIARY_ADD", at, customer={"id": cust}, beneficiary={"account_id": acct})

    hist = (add(1, 0), add(2, minutes(10)), add(3, minutes(20), acct="A-8"), add(4, minutes(30), cust="C-2"))
    assert look(transfer(at=minutes(45) + 59), *hist)("counterparty.mins_since_beneficiary_add") == 35
    assert look(transfer(), *hist[2:])("counterparty.mins_since_beneficiary_add") is MISSING
    assert look(transfer())("counterparty.mins_since_beneficiary_add") is MISSING


def test_feature_via_lookup_and_to_json():
    look_ = look(transfer(), ev(1, "SIM_SWAP", 0))
    assert look_("f.mins_since_sim_swap") == 50
    assert to_json(MISSING) is None
    assert to_json(0) == 0
    assert to_json(False) is False


def test_night0_seq6(night0):
    stored = []
    for d in night0["deliveries"]:
        body = d["event"]
        stored.append(StoredEvent(body["seq"], body["type"], parse_ts(body["ts"]), body))
    stored.sort(key=lambda e: e.seq)
    seq6 = next(e for e in stored if e.seq == 6)
    history = [e for e in stored if e.seq < 6]
    look_ = make_lookup(ctx(seq6, *history, balance=80000))
    assert look_("f.mins_since_sim_swap") == 15
    assert look_("f.out_count_10m") == 0
    assert look_("f.failed_logins_45m") == 2
    assert look_("counterparty.is_new") is True
    assert json.dumps(to_json(look_("f.mins_since_sim_swap"))) == "15"
