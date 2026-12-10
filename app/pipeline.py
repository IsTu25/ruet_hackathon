"""§10.2 decision pipeline (Person A). Calls Person B through the contract only:

    ctx    = FactContext(event, tuple(session.history), available_balance, frozenset(payees))
    lookup = facts.make_lookup(ctx)
    result = evaluator.evaluate(session.ruleset, lookup)
    facts  = {name: facts.to_json(lookup(name)) for name in evaluator.facts_read(session.ruleset)}
"""

from typing import Any

from app.session import Session


async def process(session: Session, payload: dict[str, Any]) -> tuple[int, dict]:
    """Process one in-order, valid, new event; append it to history; return (status, body)."""
    # TODO(A): SESSION_END / non-money -> ack_body(); RULES_UPDATE -> compile, adopt, ACK (never 422);
    #          ANALYST_VERDICT; money-in; frozen; funds; rules; capacity; freeze; apply; explanation
    raise NotImplementedError("pipeline.process")
