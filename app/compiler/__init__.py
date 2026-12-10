"""Rule compiler package (Person B). Person A depends only on `RuleCompiler`."""

from typing import Any, Protocol

from app.models import CompiledRuleset


class RuleCompiler(Protocol):
    async def compile(self, raw_ruleset: dict[str, Any]) -> CompiledRuleset:
        """Never raises (plan v4 #21). Always returns the new ruleset's JSON parts;
        rules that could not be compiled are dropped."""
        ...
