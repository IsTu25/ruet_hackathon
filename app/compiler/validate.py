"""Validate and cross-check a compiled condition (plan v4 #23). Pure functions, no I/O."""

import re
from typing import Any

from app.constants import MAX_NESTING, OPERATORS

_FACT_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
_QUOTED = re.compile(r'"([^"]*)"|“([^”]*)”')
_NUMBER = re.compile(r"(?<![\w.])-?\d+")
_DIGITS = re.compile(r"\d+")
# Numbers that are part of a keyword's definition, never said as a number in the rule.
_IMPLICIT_DIGITS = {"f.dev_big_60m": {"10000"}, "f.small_card_10m": {"100"}}


class InvalidCondition(ValueError):
    pass


def _is_int(value: Any) -> bool:
    return type(value) is int


def validate_condition(cond: Any, depth: int = 0) -> dict[str, Any]:
    """Return a cleaned copy of `cond` or raise InvalidCondition."""
    if not isinstance(cond, dict):
        raise InvalidCondition("condition is not an object")
    for group in ("all", "any"):
        if group in cond:
            if depth + 1 > MAX_NESTING:
                raise InvalidCondition("nesting too deep")
            children = cond[group]
            if not isinstance(children, list):
                raise InvalidCondition(f"{group} is not a list")
            return {group: [validate_condition(c, depth + 1) for c in children]}
    if "not" in cond:
        if depth + 1 > MAX_NESTING:
            raise InvalidCondition("nesting too deep")
        return {"not": validate_condition(cond["not"], depth + 1)}
    return _validate_leaf(cond)


def _validate_leaf(cond: dict[str, Any]) -> dict[str, Any]:
    fact, op = cond.get("fact"), cond.get("op")
    if not isinstance(fact, str) or not _FACT_NAME.match(fact):
        raise InvalidCondition(f"bad fact {fact!r}")
    if op not in OPERATORS:
        raise InvalidCondition(f"unknown operator {op!r}")
    value = cond.get("value")
    if op == "is_missing":
        return {"fact": fact, "op": op, "value": None}
    if op in ("eq", "neq"):
        if value is not None and not isinstance(value, (str, int, bool)):
            raise InvalidCondition("eq/neq needs a scalar value")
    elif op in ("gt", "gte", "lt", "lte"):
        if not _is_int(value):
            raise InvalidCondition("comparison needs an integer value")
    elif op in ("in", "not_in"):
        if not isinstance(value, list) or any(
                e is not None and not isinstance(e, (str, int, bool)) for e in value):
            raise InvalidCondition("in/not_in needs a list of scalars")
    elif op == "contains_any":
        if not isinstance(value, list) or any(not isinstance(e, str) for e in value):
            raise InvalidCondition("contains_any needs a list of strings")
    return {"fact": fact, "op": op, "value": value}


def _leaves(cond: dict[str, Any]):
    for key in ("all", "any"):
        if key in cond:
            for child in cond[key]:
                yield from _leaves(child)
            return
    if "not" in cond:
        yield from _leaves(cond["not"])
        return
    yield cond


def _strings_in(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for element in value:
            yield from _strings_in(element)


def _ints_in(value: Any):
    if _is_int(value):
        yield value
    elif isinstance(value, list):
        for element in value:
            yield from _ints_in(element)


def cross_check(text: str, cond: dict[str, Any]) -> str | None:
    """None if the condition agrees with the text; otherwise the reason it does not.

    Every number said outside quotes must be in the condition (as a value, inside a fact name or
    inside a string value); every number of the condition must be said somewhere in the text;
    every quoted string must be a value of the condition.
    """
    quoted = [a or b for a, b in _QUOTED.findall(text)]
    unquoted = _QUOTED.sub(" ", text)
    leaves = list(_leaves(cond))

    cond_digits: set[str] = set()
    implicit: set[str] = set()  # digits that belong to a keyword used in this condition
    cond_ints: set[int] = set()
    cond_strings: set[str] = set()
    for leaf in leaves:
        cond_digits.update(_DIGITS.findall(leaf["fact"]))
        implicit.update(_IMPLICIT_DIGITS.get(leaf["fact"], ()))
        for i in _ints_in(leaf.get("value")):
            cond_ints.add(i)
            cond_digits.add(str(abs(i)))
        for s in _strings_in(leaf.get("value")):
            cond_strings.add(s)
            cond_digits.update(_DIGITS.findall(s))

    text_numbers = _NUMBER.findall(unquoted)
    text_digits = {d for n in text_numbers for d in _DIGITS.findall(n)}
    for n in text_numbers:
        if n.startswith("-") and int(n) not in cond_ints:
            return f"negative number {n} of the text is not a value"
        digits = _DIGITS.search(n)  # _NUMBER matches always contain a digit
        if digits is not None and digits.group() not in cond_digits | implicit:
            return f"number {n} of the text is not in the condition"
    all_text_digits = text_digits | set(_DIGITS.findall(text))
    for d in cond_digits - all_text_digits:
        return f"number {d} of the condition is not in the text"
    for q in quoted:
        if q not in cond_strings:
            return f'quoted text "{q}" is not a value of the condition'
    return None

