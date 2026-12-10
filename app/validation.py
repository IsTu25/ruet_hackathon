"""§8.4 validation (Person A). Each function raises ApiError(400, code) or returns None.

Plan: .claude/plans/night-watch.plan.md — "Request handling order" and review fixes 1, 2, 17.
Remember: `type(x) is int` (bool is not int), `memo` and `counterparty.first_seen` may be null.
"""

from typing import Any


def validate_event(payload: dict[str, Any]) -> None:
    """Envelope + per-type fields + enums + timestamps. Raises ApiError(400, ...)."""
    # TODO(A): MISSING_FIELD / UNKNOWN_TYPE / INVALID_FIELD
    raise NotImplementedError("validation.validate_event")


def validate_accounts(payload: dict[str, Any], known_accounts: frozenset[str]) -> None:
    """Money event account_id and INTERNAL counterparty must be accounts of the night."""
    # TODO(A): UNKNOWN_ACCOUNT
    raise NotImplementedError("validation.validate_accounts")
