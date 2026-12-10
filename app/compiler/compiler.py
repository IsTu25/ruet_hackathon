"""English ruleset -> CompiledRuleset (Person B). Plan: Compiler section + v3 #12-14 + v4 #21-24.

- outcome (decision/reason/freeze/stop) by regex on the fixed §1.7 words (outcome.py) — not the LLM
- condition by Gemini: one call per ruleset (enabled, uncached rules; cache key = rule text)
- validate (ops, value types, nesting <= MAX_NESTING) + cross-check numbers / quoted strings vs text
- invalid -> per-rule retry -> drop the rule; all within COMPILE_TIMEOUT_S
- compile() NEVER raises: always returns the new version/default/ids/priorities/enabled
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
