"""Outcome of a rule read from its English by regex (plan v4 #22): the §1.7 words are fixed,
so the decision, reason, freeze and stop flags never depend on the LLM."""

import re
from dataclasses import dataclass

_QUOTED = re.compile(r'"[^"]*"|“[^”]*”')
_DECISIONS = (
    ("DECLINE", re.compile(r"\bdecline\s+it\b")),
    ("HOLD", re.compile(r"\bhold\s+it\b")),
    ("APPROVE", re.compile(r"\bapprove\s+it\b")),
)
_LOOSE_DECISIONS = (
    ("DECLINE", re.compile(r"\bdeclin\w*")),
    ("HOLD", re.compile(r"\bhold\w*")),
    ("APPROVE", re.compile(r"\bapprov\w*")),
)
_REASONS = (
    ("ACCOUNT_TAKEOVER", re.compile(r"\baccount\s+takeover\b")),
    ("MULE_ACTIVITY", re.compile(r"\bmule\s+activity\b")),
    ("SOCIAL_ENGINEERING_SCAM", re.compile(r"\bsocial\s+engineering\s+scam\b")),
    ("CARD_TESTING", re.compile(r"\bcard\s+testing\b")),
    ("DORMANT_REACTIVATION", re.compile(r"\bdormant\s+reactivation\b")),
    ("NONE", re.compile(r"\bno\s+fraud\s+reason\b")),
)
_FREEZE = re.compile(r"\bfreeze\s+the\s+account\b")
_STOP = re.compile(r"\b(?:do\s*n[o']?t|do\s+not|never)\s+check\s+any\s+(?:further|more|other)\s+rules?\b")
_CONTINUE = re.compile(r"\bkeep\s+checking\s+the\s+rest\b")


@dataclass(frozen=True)
class Outcome:
    decision: str
    reason: str
    freeze: bool
    stop: bool


def _normalise(text: str) -> str:
    """Lower-case, curly apostrophes straightened, quoted open-text values blanked out."""
    plain = _QUOTED.sub(" ", text)
    return plain.replace("\u2019", "'").replace("\u2018", "'").lower()


def _first(patterns, text: str) -> str | None:
    best: tuple[int, str] | None = None
    for name, pattern in patterns:
        m = pattern.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), name)
    return best[1] if best else None


def parse_outcome(text: str) -> Outcome | None:
    """None when the text names no decision (the rule cannot be run)."""
    plain = _normalise(text)
    decision = _first(_DECISIONS, plain) or _first(_LOOSE_DECISIONS, plain)
    if decision is None:
        return None
    reason = _first(_REASONS, plain) or "NONE"
    freeze = decision == "DECLINE" and bool(_FREEZE.search(plain))
    stop = bool(_STOP.search(plain)) and not _CONTINUE.search(plain)
    return Outcome(decision, reason, freeze, stop)
