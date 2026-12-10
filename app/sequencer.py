"""Reorder buffer, duplicates, gap timeout, STALE_SEQ (Person A).

Plan: "Sequencer" section + review fixes 3, 15, 16.
- duplicate key = canonical JSON of the payload without `received_at`
- received-but-unanswered seq (buffered or in flight) -> await the same future
- gap timer starts when a higher seq waits; on expiry give up every missing seq below the lowest buffered one
- EXCEPTION-SAFE (plan v4 #25): wrap each handler call in try/finally — the future always
  resolves and next_seq always advances, even if the handler throws
"""

import json
from collections.abc import Awaitable, Callable
from typing import Any

Handler = Callable[[dict[str, Any]], Awaitable[tuple[int, dict]]]


def payload_key(payload: dict[str, Any]) -> str:
    """Canonical form used to compare duplicate deliveries."""
    trimmed = {k: v for k, v in payload.items() if k != "received_at"}
    return json.dumps(trimmed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Sequencer:
    def __init__(self, gap_timeout_ms: int, first_seq: int = 1) -> None:
        self.gap_timeout_s = gap_timeout_ms / 1000
        self.next_seq = first_seq
        # TODO(A): buffer {seq: (key, payload, future)}, given_up set, answered map, timer task

    async def submit(self, payload: dict[str, Any], handler: Handler) -> tuple[int, dict]:
        """Return the response for this payload once its turn has come (or a 409)."""
        raise NotImplementedError("sequencer.submit")
