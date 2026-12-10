"""Rule compiler package (Person B). Person A depends only on `RuleCompiler`."""

from typing import Any, Protocol

from app.models import CompiledRuleset


class RuleCompiler(Protocol):
    async def compile(self, raw_ruleset: dict[str, Any]) -> CompiledRuleset:
        """Raise app.errors.CompilationFailed if the English cannot be compiled."""
        ...
