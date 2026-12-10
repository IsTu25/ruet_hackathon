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
        return httpx.Response(400)

    with pytest.raises(GeminiError, match="HTTP 400"):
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


async def test_missing_key_raises_without_calling():
    def handler(request):
        raise AssertionError("must not call")

    with pytest.raises(GeminiError, match="GEMINI_API_KEY"):
        await client_with(handler, key="").generate_json("s", "u", 1)
