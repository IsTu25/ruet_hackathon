"""System prompt for rule compilation (Person B). Plan: Compiler section + review fixes 8, 14.

Contains: condition grammar, operators + strict typing, §1.7 conventions, the full keyword
list with meanings (built from keywords.py so they never drift), "translate literally, add
nothing", the Night 0 example, and "undefined windows/scores keep their literal name".
"""

import json

from app.compiler.keywords import BUILT_INS, EVENT_FIELDS, FEATURES, _FAMILIES

_FEATURE_HELP = {
    "agents_90m": "count of distinct MFS agents among cash-outs of this account in the last 90 min, current cash-out included",
    "bills_20m": "number of earlier bill payments of this account in the 20 min before",
    "card_30m": "number of earlier card payments of this card in the 30 min before",
    "card_cnt_5m": "number of earlier card payments of this card in the 5 min before",
    "card_count_10m": "number of earlier card payments of this card in the 10 min before",
    "card_max_120m": "largest amount among card payments of this card in the 120 min, current payment included",
    "card_max_30m": "largest amount among earlier card payments of this card in the 30 min before",
    "card_txn_15m": "number of earlier card payments of this card in the 15 min before",
    "cash_count_60m": "number of earlier MFS cash-outs of the same CUSTOMER in the 60 min before",
    "cash_max_45m": "largest amount among earlier MFS cash-outs of the same ACCOUNT in the 45 min before",
    "cashouts_10m": "number of earlier MFS cash-outs of the same account in the 10 min before",
    "cp_senders_30m": "number of different sender accounts that sent to this payee in the last 30 min, current transfer included",
    "cust_amt_60m": "sum of amounts of earlier transfers or logins of this customer in the 60 min before",
    "dev_big_60m": "number of earlier transfers or MFS cash-outs from this device of 10000 Taka or more in the 60 min before",
    "dev_fail_30m": "number of earlier failed logins on this device in the 30 min before",
    "dev_people_60m": "number of different customers who logged in or transferred on this device in the 60 min before",
    "devices_60m": "number of different devices this customer logged in from in the 60 min before",
    "failed_25m": "number of earlier failed logins of this customer in the 25 min before",
    "last_memo": "memo of the latest earlier transfer of this account",
    "last_out_memo": "memo of the latest earlier transfer or MFS cash-out of this account",
    "last_reset_method": "method of the customer's latest earlier password reset",
    "mins_since_device_change": "minutes since the customer's latest device change",
    "mins_since_fail": "minutes since the customer's latest failed login",
    "mins_since_login": "minutes since the customer's latest successful login",
    "mins_since_out": "minutes since the account's latest outgoing payment (transfer, MFS cash-out, card payment or bill payment)",
    "mins_since_reset": "minutes since the customer's latest password reset",
    "mins_since_sim_swap": "minutes since the customer's latest SIM swap",
    "new_device": "the new device id of the customer's latest device change",
    "out_cnt_60m": "number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) of this account in the 60 min before",
    "out_new_sum_90m": "sum of amounts of earlier transfers of this account to never-paid payees in the 90 min before",
    "out_sum_30m_inc": "sum of amounts of outgoing payments of this account in the 30 min before, current payment INCLUDED",
    "payers_60m": "number of different sender accounts that sent to this payee in the 60 min before, current transfer NOT counted",
    "senders_15m": "number of different sender accounts that sent to this payee in the last 15 min, current transfer included",
    "senders_to_cp_60m": "number of different sender accounts that sent to this payee in the last 60 min, current transfer included",
    "small_card_10m": "number of earlier card payments of this card of 100 Taka or less in the 10 min before",
    "tr_max_60m": "largest amount among earlier transfers of this account in the 60 min before",
}
_FAMILY_HELP = {
    "failed_logins_{N}m": "number of earlier failed logins of this customer in the N min before",
    "out_count_{N}m": "number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) of this account in the N min before",
    "out_sum_{N}m": "sum of amounts of earlier outgoing payments of this account in the N min before, current payment not counted",
}
_BUILT_IN_HELP = {
    "account.balance": "money the customer can still spend just before this event",
    "txn.hour": "hour 0-23 in Dhaka when the event happened",
    "txn.geo_is_home": "true when the event's geo is exactly the customer's home geo",
    "txn.amount_pct_of_monthly_avg": "amount as a whole-number percentage of the customer's average monthly outgoing",
    "counterparty.is_new": "true for a transfer to a payee this customer has never paid before",
    "counterparty.first_seen_days": "days ago the customer first paid this payee",
    "counterparty.confirmed_fraud": "analysts confirmed this payee as a fraudster",
    "counterparty.mins_since_beneficiary_add": "minutes since the customer added this payee as a beneficiary",
}

_STATIC = """You translate ONE kind of English into JSON: bank fraud rules. Each rule text says WHEN it applies, \
what to DO, and whether to stop. You output ONLY the WHEN part as a condition tree. The outcome (decision, \
reason, freeze, stop) is read elsewhere; never include it.

## Condition grammar
leaf: {"fact": <keyword>, "op": <operator>, "value": <value>}
group: {"all": [cond, ...]} | {"any": [cond, ...]} | {"not": cond}
Nesting is at most 5 levels. Empty all is true, empty any is false.

## Operators
eq, neq: value has the same JSON type as the fact (string, number or true/false).
gt, gte, lt, lte: value is an integer; the fact must be a number.
in, not_in: value is an array. contains_any: value is an array of strings (substring match, ignoring case).
is_missing: "is missing or null"; set value to null.
Types are strict: "the number 1" -> 1, "the string \\"7000\\"" -> "7000", true/false -> true/false, null -> null.

## How the texts speak (always follow)
- Numbers are digits exactly as said: 50000, 60, -5. Copy them; never round, scale or invent numbers.
- Text in double quotes is copied EXACTLY (case, spacing, Bangla) as a string value.
- Plain-word enums map to the exact value: "sent by RTGS" -> event.rail eq "RTGS"; "elderly customers" -> \
event.customer.segment eq "ELDERLY"; "aged 60 or more" -> event.customer.age_band eq "60+"; \
"online" / "at a point of sale" -> event.entry_mode "ONLINE" / "POS"; a "transfer" -> event.type eq "TRANSFER".
- "X or more", "at least X" -> gte. "no more than X", "X or less" -> lte. "more than X" -> gt. "less than X" -> lt.
- "is not equal to", "is something other than" -> neq. "it is not the case that ..." -> {"not": ...} over the whole group.
- "is one of" -> in; "is none of" -> not_in (even for one element). "is missing or null" -> is_missing.
- "contains any of these, ignoring case: ..." -> contains_any.
- "both ... and ..." / "all of these" / "three things" -> all. "either ... or ..." / "any one of these" -> any.
- "an empty list ... never true" -> in with []. "all of an empty list of conditions ... always true" -> {"all": []}.
- "a payee they have never paid before" -> counterparty.is_new eq true.
- Outgoing payments are always said with their four kinds (transfers, MFS cash-outs, card payments or bill \
payments); pick the matching f.out_* keyword. "the amount" of the current event is event.amount.
- Pick the keyword whose meaning and window match EXACTLY. Near-duplicates exist (e.g. f.card_30m / \
f.card_cnt_5m / f.card_count_10m / f.card_txn_15m; f.cash_count_60m is per customer, f.cash_max_45m per \
account; "current event also counts" vs "does not count" distinguishes f.payers_60m from f.senders_to_cp_60m).

## Translate literally, add nothing
Say exactly what the text says. Do NOT add checks you think are sensible, do NOT drop any part, even when \
the reason or memo suggests otherwise.
If the text uses something the keyword table does not define (a risk score, a window like 40 minutes that is \
not listed, an unlisted count), do NOT substitute the nearest keyword and do not round the window. Use a \
literal name of the same shape, e.g. f.failed_logins_40m or f.risk_score; it will read as missing. \
Only f.failed_logins_{20,30,45,60}m, f.out_count_{10,15,20,25,30}m and f.out_sum_{15,30,60,90}m exist for those families.

## Output
JSON only, no prose. For the rules given, return an array: [{"id": "<rule id>", "when": <condition>}, ...] \
with one object per rule id, in the same order.

## Example
Text: "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never \
paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent \
1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before \
this one, then decline it as an account takeover, freeze the account, and don't check any further rules."
when: {"all": [{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}, \
{"fact": "counterparty.is_new", "op": "eq", "value": true}, \
{"any": [{"fact": "event.amount", "op": "gte", "value": 50000}, \
{"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]}

Text: "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM \
was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."
when: {"all": [{"fact": "f.failed_logins_45m", "op": "gte", "value": 2}, \
{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]}
"""


def _keyword_table() -> str:
    lines = ["## Keywords (the ONLY defined facts; anything else reads as missing)",
             "Event fields (current event, event.<path>; absent or null = missing):"]
    lines.append(", ".join(EVENT_FIELDS))
    lines.append("Built-in facts:")
    lines += [f"- {k}: {_BUILT_IN_HELP[k]}" for k in BUILT_INS]
    lines.append("Features (windows are minutes before this event, both ends included; 0 when nothing counts "
                 "unless the meaning says missing):")
    family_members = {f"f.{p.replace('{N}', str(n))}" for p, ns in _FAMILIES.items() for n in ns}
    for kw in FEATURES:
        if kw in family_members:
            continue
        lines.append(f"- {kw}: {_FEATURE_HELP[kw[2:]]}")
    for pattern, windows in _FAMILIES.items():
        names = ", ".join(f"f.{pattern.replace('{N}', str(n))}" for n in windows)
        lines.append(f"- {names}: {_FAMILY_HELP[pattern]}")
    return "\n".join(lines)


def build_system_prompt() -> str:
    return _STATIC + "\n" + _keyword_table() + "\n"


def build_user_prompt(rules: list[dict]) -> str:
    """rules: [{"id": ..., "text": ...}] for enabled, uncached rules. Ask for a JSON array by id."""
    return ("Translate the WHEN condition of each rule. Return the JSON array described in the "
            "instructions.\n" + json.dumps(rules, ensure_ascii=False))
