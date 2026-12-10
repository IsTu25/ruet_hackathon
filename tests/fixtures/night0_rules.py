"""FakeCompiler: Night 0 rules hard-coded from Rule Language §1.7, so Person A can test the
pipeline end-to-end before Person B's Gemini compiler exists.
Like the real compiler it never raises (plan v4 #21): unknown text -> that rule is dropped."""

from typing import Any

from app.models import CompiledRule, CompiledRuleset

ATO_02_WHEN = {"all": [
    {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
    {"fact": "counterparty.is_new", "op": "eq", "value": True},
    {"any": [
        {"fact": "event.amount", "op": "gte", "value": 50000},
        {"fact": "f.out_count_10m", "op": "gte", "value": 1},
    ]},
]}
ATO_03_WHEN = {"all": [
    {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
    {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
]}

# rule text prefix -> (when, decision, reason, freeze, stop)
_KNOWN: dict[str, tuple[dict, str, str, bool, bool]] = {
    "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer":
        (ATO_02_WHEN, "DECLINE", "ACCOUNT_TAKEOVER", True, True),
    "Decline it as an account takeover and freeze the account when three things":
        (ATO_02_WHEN, "DECLINE", "ACCOUNT_TAKEOVER", True, True),
    "If the customer has failed to log in 2 or more times in the 45 minutes":
        (ATO_03_WHEN, "HOLD", "ACCOUNT_TAKEOVER", False, False),
}


class FakeCompiler:
    async def compile(self, raw_ruleset: dict[str, Any]) -> CompiledRuleset:
        rules = []
        for raw in raw_ruleset["rules"]:
            match = next((v for k, v in _KNOWN.items() if raw["text"].startswith(k)), None)
            if match is None:
                continue  # dropped: never matches
            when, decision, reason, freeze, stop = match
            rules.append(CompiledRule(raw["id"], raw["priority"], raw["enabled"],
                                      when, decision, reason, freeze, stop))
        default = raw_ruleset["default"]
        return CompiledRuleset(raw_ruleset["version"], default["decision"],
                               default["reason"], tuple(rules))
