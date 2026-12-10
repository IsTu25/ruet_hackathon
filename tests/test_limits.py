"""Resource limits from the ECC security review: an unauthenticated caller must not be able to
exhaust memory during the 48-hour graded window. Limits sit far above anything a real night uses."""

from types import SimpleNamespace

from app.session import SessionRegistry
from tests.test_validation import event


def night_event(kind: str, seq: int, sid: str) -> dict:
    payload = event(kind, seq)
    payload["session_id"] = sid
    return payload


async def test_oversized_body_is_rejected_before_parsing(client):
    raw = b'{"pad":"' + b"x" * 1_100_000 + b'"}'
    resp = await client.post("/decide", content=raw)
    assert (resp.status_code, resp.json()) == (413, {"error": "PAYLOAD_TOO_LARGE"})


async def test_seq_absurdly_far_ahead_is_rejected_not_buffered(client):
    start = await client.post("/decide", json=night_event("SESSION_START", 1, "T-far"))
    assert start.status_code == 200
    resp = await client.post("/decide", json=night_event("LOGIN", 1_000_000, "T-far"))
    assert (resp.status_code, resp.json()) == (400, {"error": "INVALID_FIELD"})


async def test_seq_moderately_ahead_is_still_buffered_and_processed(client):
    await client.post("/decide", json=night_event("SESSION_START", 1, "T-near"))
    resp = await client.post("/decide", json=night_event("LOGIN", 3, "T-near"))   # seq 2 never comes
    assert resp.status_code == 200


def test_idle_sessions_are_evicted_when_a_new_night_starts():
    now = [0.0]
    registry = SessionRegistry(idle_s=100, clock=lambda: now[0])
    registry.add(SimpleNamespace(session_id="old"))
    registry.add(SimpleNamespace(session_id="busy"))
    now[0] = 90
    assert registry.get("busy") is not None          # activity keeps a night alive
    now[0] = 150
    registry.add(SimpleNamespace(session_id="new"))
    assert registry.get("old") is None
    assert registry.get("busy") is not None and registry.get("new") is not None
