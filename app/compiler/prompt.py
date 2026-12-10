"""System prompt for rule compilation (Person B). Plan: Compiler section + review fixes 8, 14.

Must contain: condition grammar, operators + strict typing, §1.7 conventions, outcome words,
the full keyword list (keywords.py), "translate literally, add nothing", the Night 0 example,
and "undefined windows/scores keep their literal name (e.g. f.failed_logins_40m)".
"""

import json


def build_system_prompt() -> str:
    # TODO(B)
    raise NotImplementedError("prompt.build_system_prompt")


def build_user_prompt(rules: list[dict]) -> str:
    """rules: [{"id": ..., "text": ...}] for enabled, uncached rules. Ask for a JSON array by id."""
    return json.dumps(rules, ensure_ascii=False)
