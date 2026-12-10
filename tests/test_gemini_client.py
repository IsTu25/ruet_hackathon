import asyncio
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
    monkeypatch.delenv("GEMINI_API_KEYS", raising=False)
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


# --- model chain checked live on 2026-12-10 19:45: gemini-2.5-flash -> 404 for this key;
# lite models reject thinkingBudget=0 with 400 but answer without it -------------------------------
async def test_lite_models_are_sent_without_thinking_config():
    import json

    bodies = {}

    def handler(request):
        model = str(request.url).split("/models/")[1].split(":")[0]
        bodies[model] = json.loads(request.content)
        return httpx.Response(503) if model == "gemini-3.5-flash" else ok("fine")

    c = client_with(handler, models=("gemini-3.5-flash", "gemini-flash-lite-latest"))
    assert await c.generate_json("s", "u", 2) == "fine"
    assert "thinkingConfig" in bodies["gemini-3.5-flash"]["generationConfig"]
    assert "thinkingConfig" not in bodies["gemini-flash-lite-latest"]["generationConfig"]


def test_default_chain_uses_models_that_answer_for_the_key(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert GeminiClient(api_key="k")._models == ("gemini-3.5-flash", "gemini-flash-lite-latest")


# --- quota saver: a model that said 429 is skipped for a while ---------------------------------------
async def test_rate_limited_model_is_skipped_on_the_next_call():
    calls = []

    def handler(request):
        model = "m1" if "m1:" in str(request.url) else "m2"
        calls.append(model)
        return httpx.Response(429) if model == "m1" else ok("fine")

    c = client_with(handler)
    assert await c.generate_json("s", "u", 2) == "fine"
    assert await c.generate_json("s", "u", 2) == "fine"
    assert calls == ["m1", "m2", "m2"]     # m1 cooling down after its 429


async def test_all_models_cooling_down_are_still_tried():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(429)

    c = client_with(handler)
    for _ in range(2):
        with pytest.raises(GeminiError):
            await c.generate_json("s", "u", 2)
    assert len(calls) == 4                 # better to try than to drop the rules unasked


async def test_cooling_model_is_still_a_last_resort():
    seen = {"m1": 0, "m2": 0}

    def handler(request):
        model = "m1" if "m1:" in str(request.url) else "m2"
        seen[model] += 1
        if model == "m1":
            return httpx.Response(429) if seen["m1"] == 1 else ok("from m1")
        return ok("from m2") if seen["m2"] == 1 else httpx.Response(503)

    c = client_with(handler)
    assert await c.generate_json("s", "u", 2) == "from m2"     # m1 429 -> cooling
    assert await c.generate_json("s", "u", 2) == "from m1"     # m2 503: cooling m1 is still tried


# --- key pool: GEMINI_API_KEYS, each model tried on every key before the next model ------------------
def keyed_client(handler, keys=("k1", "k2"), models=("m1", "m2")):
    c = GeminiClient(api_keys=keys, models=models)
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return c


def lane(request):
    model = str(request.url).split("/models/")[1].split(":")[0]
    return f"{model}/{request.headers['x-goog-api-key']}"


async def test_slow_model_is_hedged_by_the_other_model_not_another_key(monkeypatch):
    monkeypatch.setattr("app.compiler.gemini._HEDGE_AFTER_S", 0.05)
    calls = []

    async def handler(request):
        calls.append(lane(request))
        if lane(request).startswith("m1/"):
            await asyncio.sleep(1)
        return ok(lane(request))

    c = keyed_client(handler)
    assert await c.generate_json("s", "u", 2) == "m2/k1"
    assert calls[:2] == ["m1/k1", "m2/k1"]


async def test_rate_limited_key_falls_through_to_the_next_key():
    calls = []

    def handler(request):
        calls.append(lane(request))
        if lane(request) == "m1/k1":
            return httpx.Response(429)
        return httpx.Response(503) if lane(request).startswith("m2/") else ok("fine")

    c = keyed_client(handler)
    assert await c.generate_json("s", "u", 2) == "fine"
    assert calls == ["m1/k1", "m2/k1", "m1/k2"]
    calls.clear()
    assert await c.generate_json("s", "u", 2) == "fine"
    assert calls == ["m2/k1", "m1/k2"]                 # m1/k1 cooling after its 429


async def test_forbidden_key_is_skipped_when_other_keys_exist():
    calls = []

    def handler(request):
        calls.append(lane(request))
        return httpx.Response(403) if lane(request).endswith("/k1") else ok("fine")

    c = keyed_client(handler)
    assert await c.generate_json("s", "u", 2) == "fine"
    calls.clear()
    assert await c.generate_json("s", "u", 2) == "fine"
    assert calls == ["m1/k2"]                          # k1 skipped on every model


def test_keys_come_from_gemini_api_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEYS", " a, b,,a ")
    monkeypatch.setenv("GEMINI_API_KEY", "c")
    assert GeminiClient()._keys == ("a", "b")
    monkeypatch.delenv("GEMINI_API_KEYS")
    assert GeminiClient()._keys == ("c",)
