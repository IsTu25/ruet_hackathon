"""HTTP contract (Person A)."""

import pytest


async def test_health_returns_ok(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b'"text"', b"", b"\xff\xfe"])
async def test_decide_rejects_non_object_body_with_malformed_json(client, raw):
    resp = await client.post("/decide", content=raw)
    assert resp.status_code == 400
    assert resp.json() == {"error": "MALFORMED_JSON"}


@pytest.mark.skip(reason="TODO(A): enable once service._decide is implemented")
async def test_night0_end_to_end_with_fake_compiler(client, night0):
    """Replay Night 0 in delivery order (ooo block concurrently) with FakeCompiler; compare bodies."""
