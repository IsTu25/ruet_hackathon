"""Condition evaluation and rule ordering (Person B). Plan: "Pipeline step 4", "Facts", review fix 20.

Contract with Person A:
    evaluate(ruleset, lookup) -> EvalResult
    facts_read(ruleset)       -> tuple of defined built-in/feature names read by enabled rules
"""

from collections.abc import Callable
from typing import Any

from app.models import CompiledRuleset, EvalResult

Lookup = Callable[[str], Any]


def eval_condition(cond: dict[str, Any], lookup: Lookup) -> bool:
    """all/any/not/leaf. Missing or wrong type -> leaf False (also neq/not_in); is_missing True."""
    # TODO(B)
    raise NotImplementedError("evaluator.eval_condition")


def evaluate(ruleset: CompiledRuleset, lookup: Lookup) -> EvalResult:
    """Run ruleset.active_rules(); stop on a matching stop rule; default if nothing matched."""
    # TODO(B)
    raise NotImplementedError("evaluator.evaluate")


def facts_read(ruleset: CompiledRuleset) -> tuple[str, ...]:
    """Defined built-ins/features (keywords.DEFINED_FACTS) read by enabled rules, first-seen order."""
    # TODO(B)
    raise NotImplementedError("evaluator.facts_read")
