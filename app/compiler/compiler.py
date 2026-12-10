"""English ruleset -> CompiledRuleset (Person B). Plan: Compiler section + review fixes 12, 13, 14.

- one Gemini call per ruleset, only enabled rules not in the cache (cache key = rule text)
- validate output (ops, value types, enums, freeze only on DECLINE, nesting <= MAX_NESTING)
- invalid -> one retry within COMPILE_TIMEOUT_S -> else raise CompilationFailed
- disabled rules are kept with enabled=False and an empty condition (never evaluated)
"""

from typing import Any

from app.compiler.gemini import GeminiClient
from app.models import CompiledRuleset


class GeminiRuleCompiler:
    def __init__(self, client: GeminiClient | None = None) -> None:
        self._client = client or GeminiClient()
        self._cache: dict[str, dict[str, Any]] = {}  # rule text -> {"when","then","stop"}

    async def compile(self, raw_ruleset: dict[str, Any]) -> CompiledRuleset:
        # TODO(B)
        raise NotImplementedError("compiler.compile")
