"""Sequencer (Person A): order, duplicates, gap timeout, STALE_SEQ, exception safety."""

import asyncio

from app.sequencer import Sequencer

GAP_MS = 100


def ev(seq: int, **extra) -> dict:
    return {"session_id": "S", "seq": seq, "type": "LOGIN", "received_at": f"r{seq}", **extra}


class Recorder:
    """Fake handler: records processing order, answers {"seq": n}."""

    def __init__(self, delays: dict[int, float] | None = None, fail: set[int] | None = None):
        self.calls: list[int] = []
        self.delays = delays or {}
        self.fail = fail or set()

    async def __call__(self, payload: dict) -> tuple[int, dict]:
        seq = payload["seq"]
        self.calls.append(seq)
        await asyncio.sleep(self.delays.get(seq, 0))
        if seq in self.fail:
            raise RuntimeError("boom")
        return 200, {"seq": seq}


def make(rec: Recorder, gap_ms: int = GAP_MS) -> Sequencer:
    return Sequencer(gap_timeout_ms=gap_ms, handler=rec)


async def later(delay: float, coro):
    await asyncio.sleep(delay)
    return await coro


async def test_in_order_events_are_processed_and_answered():
    rec = Recorder()
    seq = make(rec)
    assert await seq.submit(ev(1)) == (200, {"seq": 1})
    assert await seq.submit(ev(2)) == (200, {"seq": 2})
    assert rec.calls == [1, 2]


async def test_out_of_order_wave_is_processed_in_seq_order():
    rec = Recorder()
    seq = make(rec)
    await seq.submit(ev(1))
    r4, r3 = await asyncio.gather(seq.submit(ev(3)), later(0.02, seq.submit(ev(2))))
    assert (r4, r3) == ((200, {"seq": 3}), (200, {"seq": 2}))
    assert rec.calls == [1, 2, 3]


async def test_duplicate_after_answer_returns_stored_response_without_reprocessing():
    rec = Recorder()
    seq = make(rec)
    first = await seq.submit(ev(1))
    again = await seq.submit(ev(1, received_at="different network delay"))
    assert again == first and rec.calls == [1]


async def test_duplicate_with_different_payload_is_payload_mismatch():
    seq = make(Recorder())
    await seq.submit(ev(1))
    assert await seq.submit(ev(1, device_id="other")) == (409, {"error": "PAYLOAD_MISMATCH"})


async def test_duplicate_of_buffered_seq_shares_the_answer():
    rec = Recorder()
    seq = make(rec, gap_ms=2000)
    await seq.submit(ev(1))
    a, b, c = await asyncio.gather(seq.submit(ev(3)), later(0.01, seq.submit(ev(3))),
                                   later(0.03, seq.submit(ev(2))))
    assert a == b == (200, {"seq": 3}) and rec.calls == [1, 2, 3]


async def test_mismatched_duplicate_of_buffered_seq_is_409():
    seq = make(Recorder(), gap_ms=2000)
    await seq.submit(ev(1))
    waiting = asyncio.create_task(seq.submit(ev(3)))
    await asyncio.sleep(0.01)
    assert await seq.submit(ev(3, geo="x")) == (409, {"error": "PAYLOAD_MISMATCH"})
    await seq.submit(ev(2))
    assert await waiting == (200, {"seq": 3})


async def test_duplicate_of_in_flight_seq_shares_the_answer():
    rec = Recorder(delays={1: 0.1})
    seq = make(rec)
    a, b = await asyncio.gather(seq.submit(ev(1)), later(0.02, seq.submit(ev(1))))
    assert a == b and rec.calls == [1]


async def test_missing_seq_is_given_up_after_gap_timeout_and_late_copy_is_stale():
    rec = Recorder()
    seq = make(rec)
    await seq.submit(ev(1))
    start = asyncio.get_running_loop().time()
    assert await seq.submit(ev(3)) == (200, {"seq": 3})
    waited = asyncio.get_running_loop().time() - start
    assert 0.08 <= waited < 0.5
    assert rec.calls == [1, 3]
    assert await seq.submit(ev(2)) == (409, {"error": "STALE_SEQ"})


async def test_consecutive_lost_seqs_are_given_up_in_one_timeout():
    rec = Recorder()
    seq = make(rec, gap_ms=200)
    await seq.submit(ev(1))
    start = asyncio.get_running_loop().time()
    await seq.submit(ev(4))
    assert asyncio.get_running_loop().time() - start < 0.35   # one timeout = 0.2 s, two = 0.4 s
    assert await seq.submit(ev(2)) == (409, {"error": "STALE_SEQ"})
    assert await seq.submit(ev(3)) == (409, {"error": "STALE_SEQ"})


async def test_received_seq_still_processing_is_never_given_up():
    rec = Recorder(delays={2: 0.3})
    seq = make(rec)
    await seq.submit(ev(1))
    results = await asyncio.gather(seq.submit(ev(2)), later(0.01, seq.submit(ev(3))))
    assert results == [(200, {"seq": 2}), (200, {"seq": 3})]
    assert rec.calls == [1, 2, 3]


async def test_handler_exception_answers_that_event_and_night_continues():
    rec = Recorder(fail={2})
    seq = make(rec)
    await seq.submit(ev(1))
    r2, r3 = await asyncio.gather(seq.submit(ev(2)), later(0.01, seq.submit(ev(3))))
    assert r2[0] == 500 and "error" in r2[1]
    assert r3 == (200, {"seq": 3})


async def test_old_gap_timer_does_not_cut_a_new_gap_short():
    rec = Recorder()
    seq = make(rec, gap_ms=200)
    await seq.submit(ev(1))
    t3 = asyncio.create_task(seq.submit(ev(3)))              # gap at 2, timer starts
    await asyncio.sleep(0.15)
    await seq.submit(ev(2))                                    # fills the gap
    await t3
    t5 = asyncio.create_task(seq.submit(ev(5)))              # new gap at 4
    await asyncio.sleep(0.12)                                  # old timer would have fired by now
    assert await seq.submit(ev(4)) == (200, {"seq": 4})
    assert await t5 == (200, {"seq": 5})
    assert rec.calls == [1, 2, 3, 4, 5]


async def test_cancelled_waiting_request_does_not_lose_the_event():
    rec = Recorder()
    seq = make(rec, gap_ms=2000)
    await seq.submit(ev(1))
    waiting = asyncio.create_task(seq.submit(ev(3)))
    await asyncio.sleep(0.01)
    waiting.cancel()
    await seq.submit(ev(2))
    await asyncio.sleep(0.01)
    assert rec.calls == [1, 2, 3]
    assert await seq.submit(ev(3)) == (200, {"seq": 3})
