"""Reorder buffer, duplicates, gap timeout, STALE_SEQ (Person A).

Plan: "Sequencer" section + v3 fixes 3, 15, 16 + v4 #25.
- duplicate key = canonical JSON of the payload without `received_at`
- received-but-unanswered seq (buffered or in flight) -> await the same future
- gap timer starts when a higher seq waits; on expiry give up every missing seq below the lowest
  buffered one; a timer is bound to the gap it was started for, so it never cuts a newer gap short
- one drain task per night processes events strictly one at a time, in seq order
- EXCEPTION-SAFE: the future always resolves and next_seq always advances, even if the handler throws
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.constants import PAYLOAD_MISMATCH, STALE_SEQ

log = logging.getLogger("night_watch.sequencer")

Response = tuple[int, dict]
Handler = Callable[[dict[str, Any]], Awaitable[Response]]
INTERNAL_ERROR: Response = (500, {"error": "INTERNAL"})


def payload_key(payload: dict[str, Any]) -> str:
    """Canonical form used to compare duplicate deliveries."""
    trimmed = {k: v for k, v in payload.items() if k != "received_at"}
    return json.dumps(trimmed, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Sequencer:
    def __init__(self, gap_timeout_ms: int, handler: Handler, first_seq: int = 1) -> None:
        self.gap_timeout_s = gap_timeout_ms / 1000
        self.next_seq = first_seq
        self._handler = handler
        self._answered: dict[int, tuple[str, Response]] = {}
        self._pending: dict[int, tuple[str, dict[str, Any], asyncio.Future]] = {}
        self._drain_task: asyncio.Task | None = None
        self._timer: asyncio.Task | None = None
        self._timer_gap: int | None = None

    async def submit(self, payload: dict[str, Any]) -> Response:
        """Return the response for this payload once its turn has come (or a 409)."""
        seq, key = payload["seq"], payload_key(payload)
        if seq in self._answered:
            stored_key, response = self._answered[seq]
            return response if stored_key == key else (409, {"error": PAYLOAD_MISMATCH})
        if seq in self._pending:
            stored_key, _, future = self._pending[seq]
            if stored_key != key:
                return 409, {"error": PAYLOAD_MISMATCH}
            return await asyncio.shield(future)
        if seq < self.next_seq:
            return 409, {"error": STALE_SEQ}
        future = asyncio.get_running_loop().create_future()
        self._pending[seq] = (key, payload, future)
        self._kick()
        return await asyncio.shield(future)

    # --- internals ------------------------------------------------------------

    def _kick(self) -> None:
        """Start draining if the next seq is here; otherwise make sure a gap timer runs."""
        idle = self._drain_task is None or self._drain_task.done()
        if idle and self.next_seq in self._pending:
            self._drain_task = asyncio.create_task(self._drain())
            return
        self._arm_timer()

    async def _drain(self) -> None:
        while self.next_seq in self._pending:
            seq = self.next_seq
            key, payload, future = self._pending[seq]
            response = INTERNAL_ERROR
            try:
                response = await self._handler(payload)
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if task is not None and task.cancelling():
                    raise                           # real cancellation of the drain task
                log.exception("handler raised CancelledError on seq %s", seq)
            except Exception:
                log.exception("handler failed on seq %s", seq)
            finally:
                self._answered[seq] = (key, response)
                del self._pending[seq]
                self.next_seq = seq + 1
                if not future.done():
                    future.set_result(response)
        self._arm_timer()

    def _arm_timer(self) -> None:
        has_gap = bool(self._pending) and self.next_seq not in self._pending
        if not has_gap:
            return
        if self._timer is not None and not self._timer.done() and self._timer_gap == self.next_seq:
            return
        if self._timer is not None and not self._timer.done():
            self._timer.cancel()
        self._timer_gap = self.next_seq
        self._timer = asyncio.create_task(self._expire(self.next_seq))

    async def _expire(self, gap_seq: int) -> None:
        await asyncio.sleep(self.gap_timeout_s)
        if self.next_seq != gap_seq or gap_seq in self._pending or not self._pending:
            return
        lowest = min(self._pending)
        log.warning("gap timeout: giving up seq %s..%s", gap_seq, lowest - 1)
        self.next_seq = lowest
        self._timer = None
        self._kick()
