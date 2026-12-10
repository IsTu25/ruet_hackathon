"""Condition evaluation and rule ordering (Person B). Plan: "Pipeline step 4", "Facts", review fix 20.

Contract with Person A:
    evaluate(ruleset, lookup) -> EvalResult
    facts_read(ruleset)       -> tuple of defined built-in/feature names read by enabled rules
"""

import unicodedata
from collections.abc import Callable
from collections.abc import Mapping
from typing import Any

from app.compiler.keywords import DEFINED_FACTS
from app.constants import DECISION_SEVERITY, FRAUD_REASONS, NONE_REASON
from app.models import MISSING, CompiledRuleset, EvalResult

Lookup = Callable[[str], Any]


def _absent(value: Any) -> bool:
    return value is MISSING or value is None


def _same(a: Any, b: Any) -> bool:
    """Equal with the same JSON type; a bool is never a number."""
    return type(a) is type(b) and a == b


def _is_num(value: Any) -> bool:
    return type(value) is int


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


def _leaf(cond: dict[str, Any], lookup: Lookup) -> bool:
    op = cond.get("op")
    fact_name = cond.get("fact")
    if not isinstance(fact_name, str):
        return False
    fact = lookup(fact_name)
    if op == "is_missing":
        return _absent(fact)
    if _absent(fact):
        return False
    value = cond.get("value")
    if op in ("eq", "neq"):
        if type(fact) is not type(value):
            return False
        return (fact == value) if op == "eq" else (fact != value)
    if op in ("gt", "gte", "lt", "lte"):
        if not (_is_num(fact) and _is_num(value)):
            return False
        return {"gt": fact > value, "gte": fact >= value,
                "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        found = any(_same(fact, element) for element in value)
        return found if op == "in" else not found
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        haystack = _fold(fact)
        return any(isinstance(e, str) and _fold(e) in haystack for e in value)
    return False


def eval_condition(cond: Mapping[str, Any], lookup: Lookup) -> bool:
    """all/any/not/leaf. Missing or wrong type -> leaf False (also neq/not_in); is_missing True."""
    if not isinstance(cond, dict):
        return False
    if "all" in cond:
        children = cond["all"]
        return isinstance(children, list) and all(eval_condition(c, lookup) for c in children)
    if "any" in cond:
        children = cond["any"]
        return isinstance(children, list) and any(eval_condition(c, lookup) for c in children)
    if "not" in cond:
        return not eval_condition(cond["not"], lookup)
    return _leaf(cond, lookup)


def evaluate(ruleset: CompiledRuleset, lookup: Lookup) -> EvalResult:
    """Run ruleset.active_rules(); stop on a matching stop rule; default if nothing matched."""
    matched = []
    for rule in ruleset.active_rules():
        if eval_condition(rule.when, lookup):
            matched.append(rule)
            if rule.stop:
                break
    if not matched:
        return EvalResult(ruleset.default_decision, (ruleset.default_reason,), (), False)

    decision = max((r.decision for r in matched), key=lambda d: DECISION_SEVERITY[d])
    reasons: list[str] = []
    for rule in matched:  # organizer clarification: reasons only from rules with the winning decision
        if rule.decision == decision and rule.reason not in reasons:
            reasons.append(rule.reason)
    if any(r in FRAUD_REASONS for r in reasons):
        reasons = [r for r in reasons if r != NONE_REASON]
    freeze = decision == "DECLINE" and any(r.freeze and r.decision == "DECLINE" for r in matched)
    return EvalResult(decision, tuple(reasons), tuple(r.id for r in matched), freeze)


def _collect(cond: Any, names: list[str]) -> None:
    if not isinstance(cond, dict):
        return
    for key in ("all", "any"):
        if isinstance(cond.get(key), list):
            for child in cond[key]:
                _collect(child, names)
            return
    if "not" in cond:
        _collect(cond["not"], names)
        return
    name = cond.get("fact")
    if isinstance(name, str) and name in DEFINED_FACTS and name not in names:
        names.append(name)


def facts_read(ruleset: CompiledRuleset) -> tuple[str, ...]:
    """Defined built-ins/features (keywords.DEFINED_FACTS) read by enabled rules, first-seen order."""
    names: list[str] = []
    for rule in ruleset.active_rules():
        _collect(rule.when, names)
    return tuple(names)
