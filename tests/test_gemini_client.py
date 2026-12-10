import httpx
import pytest

from app.compiler.gemini import GeminiClient, GeminiError


def client_with(handler, key="k", models=("m1", "m2")):
    c = GeminiClient(api_key=key, models=models)
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return c


def ok(text):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


async def test_success_sends_key_in_header_not_url():
    seen = []

    def handler(request):
        seen.append(request)
        return ok("[1]")

    assert await client_with(handler).generate_json("sys", "user", 1) == "[1]"
    req = seen[0]
    assert req.headers["x-goog-api-key"] == "k" and "k" not in str(req.url).replace("m1", "")
    assert "m1:generateContent" in str(req.url)


async def test_retryable_status_falls_back_to_next_model():
    def handler(request):
        return httpx.Response(503) if "m1:" in str(request.url) else ok("fine")

    assert await client_with(handler).generate_json("s", "u", 1) == "fine"


async def test_non_retryable_status_stops():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(403)

    with pytest.raises(GeminiError, match="HTTP 403"):
        await client_with(handler).generate_json("s", "u", 1)
    assert len(calls) == 1


async def test_transport_error_tries_next_model_then_raises():
    def handler(request):
        raise httpx.ConnectError("down")

    with pytest.raises(GeminiError, match="ConnectError"):
        await client_with(handler).generate_json("s", "u", 1)


async def test_unexpected_shape_raises():
    with pytest.raises(GeminiError, match="shape"):
        await client_with(lambda r: httpx.Response(200, json={"candidates": []})).generate_json("s", "u", 1)


async def test_missing_key_raises_without_calling(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    def handler(request):
        raise AssertionError("must not call")

    with pytest.raises(GeminiError, match="GEMINI_API_KEY"):
        await client_with(handler, key="").generate_json("s", "u", 1)


async def test_slow_primary_is_hedged_by_the_next_model(monkeypatch):
    import asyncio

    import app.compiler.gemini as module

    monkeypatch.setattr(module, "_HEDGE_AFTER_S", 0.05)

    async def handler(request):
        if "m1:" in str(request.url):
            await asyncio.sleep(2)
        return ok("fast")

    assert await client_with(handler).generate_json("s", "u", 3) == "fast"


async def test_overall_deadline_is_respected():
    import asyncio

    async def handler(request):
        await asyncio.sleep(5)
        return ok("late")

    with pytest.raises(GeminiError):
        await asyncio.wait_for(client_with(handler).generate_json("s", "u", 0.5), 2)


async def test_keys_are_rotated_round_robin(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.headers["x-goog-api-key"])
        return ok("x")

    c = client_with(handler, key="k1, k2")
    for _ in range(3):
        await c.generate_json("s", "u", 1)
    assert seen == ["k1", "k2", "k1"]
