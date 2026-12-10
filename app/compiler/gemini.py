"""Minimal async Gemini REST client (Person B). Verified with the team key on 2026-12-10:
gemini-2.5-flash answers in ~1.5 s (sometimes 3 s+, sometimes 503); gemini-3.5-flash works but is slow
with thinking on, so thinking is disabled; gemini-2.5-flash-lite is 404 for this key."""

import asyncio
import logging
import os
import time

import httpx

from app.constants import DEFAULT_GEMINI_MODEL, FALLBACK_GEMINI_MODEL

log = logging.getLogger("night_watch.gemini")
_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_RETRYABLE = {400, 404, 429, 500, 503}  # any other status (e.g. 401/403 bad key) stops at once
_HEDGE_AFTER_S = 1.8  # start the next model if the current one has not answered by then


class GeminiError(Exception):
    pass


class _Fatal(GeminiError):
    """A status no other model will fix (bad request, bad key): stop at once."""


class GeminiClient:
    def __init__(self, api_key: str | None = None, models: tuple[str, ...] | None = None) -> None:
        # GEMINI_API_KEYS (comma separated) spreads calls over several free-tier quotas.
        keys = api_key or os.environ.get("GEMINI_API_KEYS") or os.environ.get("GEMINI_API_KEY", "")
        self._keys = [k.strip() for k in keys.split(",") if k.strip()]
        self._api_key = self._keys[0] if self._keys else ""
        self._next_key = 0
        primary = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._models = models or tuple(dict.fromkeys((primary, FALLBACK_GEMINI_MODEL)))
        self._http = httpx.AsyncClient()

    async def generate_json(self, system: str, user: str, timeout_s: float) -> str:
        """Return the model's JSON text. Models are tried in order; a slow one is hedged by the next.
        Raises GeminiError on failure."""
        if not self._keys:
            raise GeminiError("GEMINI_API_KEY is not set")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                 "thinkingConfig": {"thinkingBudget": 0}},  # fast + stable
        }
        deadline = time.monotonic() + timeout_s
        errors: list[str] = []
        pending: set[asyncio.Task] = set()
        queue = list(self._models)
        try:
            while queue or pending:
                if queue and (not pending or len(pending) < 2):
                    # Start the next model now if nothing is running, else after the hedge delay.
                    model = queue.pop(0)
                    headers = {"x-goog-api-key": self._keys[self._next_key % len(self._keys)]}
                    self._next_key += 1  # round-robin: each call (and each hedge) uses the next key
                    pending.add(asyncio.ensure_future(self._call(model, body, headers, deadline)))
                wait = min(_HEDGE_AFTER_S, max(0.05, deadline - time.monotonic())) if queue else \
                    max(0.05, deadline - time.monotonic())
                done, pending = await asyncio.wait(pending, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    try:
                        return task.result()
                    except _Fatal:
                        raise
                    except GeminiError as exc:
                        errors.append(str(exc))
                if time.monotonic() >= deadline:
                    errors.append("deadline reached")
                    break
        finally:
            for task in pending:
                task.cancel()
        raise GeminiError("; ".join(errors) or "no model tried")

    async def _call(self, model: str, body: dict, headers: dict, deadline: float) -> str:
        timeout = max(0.2, deadline - time.monotonic())
        try:
            resp = await self._http.post(_URL.format(model=model), json=body, headers=headers, timeout=timeout)
        except httpx.HTTPError as exc:
            log.warning("gemini transport error %s: %s", model, type(exc).__name__)
            raise GeminiError(f"{model}: {type(exc).__name__}") from exc
        if resp.status_code == 200:
            try:
                return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError, ValueError) as exc:
                raise GeminiError(f"{model}: unexpected response shape") from exc
        log.warning("gemini error %s: HTTP %s", model, resp.status_code)
        error = GeminiError if resp.status_code in _RETRYABLE else _Fatal
        raise error(f"{model}: HTTP {resp.status_code}")
