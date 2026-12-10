"""Built-in facts + event.* lookup (Person B). Plan: "Facts" section + review fixes 6, 7.

Contract with Person A:
    lookup = make_lookup(ctx)   # memoised per event; returns MISSING for absent/null/undefined
    to_json(value)              # MISSING -> None for the "facts" response field
"""

from collections.abc import Callable
from typing import Any

from app.models import MISSING, FactContext


def make_lookup(ctx: FactContext) -> Callable[[str], Any]:
    cache: dict[str, Any] = {}

    def lookup(name: str) -> Any:
        if name not in cache:
            cache[name] = _resolve(name, ctx)
        return cache[name]

    return lookup


def to_json(value: Any) -> Any:
    return None if value is MISSING else value


def _resolve(name: str, ctx: FactContext) -> Any:
    # TODO(B): event.<path> -> walk ctx.event.body (null -> MISSING)
    #          account.* / txn.* / counterparty.* built-ins
    #          f.* -> features.compute_feature(name, ctx)
    #          anything else -> MISSING
    raise NotImplementedError("facts._resolve")
