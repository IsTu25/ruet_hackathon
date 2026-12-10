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
_COOLDOWN_STATUSES = {404, 429}  # model unavailable or rate-limited: skip it for a while
_COOLDOWN_S = 60.0
_BAD_KEY_STATUSES = {401, 403}  # with more than one key: skip that key, keep the others
_BAD_KEY_COOLDOWN_S = 3600.0
_HEDGE_AFTER_S = 1.8  # start the next model if the current one has not answered by then


def _body_for(model: str, body: dict) -> dict:
    """Lite models reject thinkingConfig {thinkingBudget: 0} with HTTP 400; they do not think anyway."""
    if "lite" not in model:
        return body
    config = {k: v for k, v in body["generationConfig"].items() if k != "thinkingConfig"}
    return {**body, "generationConfig": config}


def _keys_from(explicit: tuple[str, ...] | None) -> tuple[str, ...]:
    """Explicit keys, else GEMINI_API_KEYS (comma-separated), else GEMINI_API_KEY; blanks and repeats dropped."""
    raw = explicit or tuple(os.environ.get("GEMINI_API_KEYS", "").split(",")) or ()
    keys = tuple(dict.fromkeys(k.strip() for k in raw if k and k.strip()))
    if keys:
        return keys
    single = os.environ.get("GEMINI_API_KEY", "").strip()
    return (single,) if single else ()


def _consume(task: "asyncio.Future[str]") -> None:
    if not task.cancelled():
        task.exception()


class GeminiError(Exception):
    pass


class _Fatal(GeminiError):
    """A status no other model will fix (bad request, bad key): stop at once."""


class GeminiClient:
    def __init__(self, api_key: str | None = None, models: tuple[str, ...] | None = None,
                 api_keys: tuple[str, ...] | None = None) -> None:
        self._keys = _keys_from(api_keys or ((api_key,) if api_key else None))
        primary = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._models = models or tuple(dict.fromkeys((primary, FALLBACK_GEMINI_MODEL)))
        self._http = httpx.AsyncClient()
        # (model, key) -> monotonic time that lane may be used again (after 404/429, or 401/403 on a key)
        self._cooling_until: dict[tuple[str, str], float] = {}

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
        queue = self._usable_lanes()
        try:
            while queue or pending:
                if queue and (not pending or len(pending) < 2):
                    # Start the next model now if nothing is running, else after the hedge delay.
                    model, key = queue.pop(0)
                    task = asyncio.ensure_future(self._call(model, key, body, deadline))
                    task.add_done_callback(_consume)  # a loser's exception must never go unretrieved
                    pending.add(task)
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

    def _usable_lanes(self) -> list[tuple[str, str]]:
        """(model, key) lanes, keys interleaved: m1/k1, m2/k1, m1/k2, ... so the hedge of a slow model is
        always the other model, and a 429 still falls through to the next key. Lanes cooling down are
        moved to the end as a last resort."""
        now = time.monotonic()
        lanes = [(m, k) for k in self._keys for m in self._models]
        usable = [lane for lane in lanes if self._cooling_until.get(lane, 0.0) <= now]
        return usable + [lane for lane in lanes if lane not in usable]

    async def _call(self, model: str, key: str, body: dict, deadline: float) -> str:
        timeout = max(0.2, deadline - time.monotonic())
        try:
            resp = await self._http.post(_URL.format(model=model), json=_body_for(model, body),
                                         headers={"x-goog-api-key": key}, timeout=timeout)
        except httpx.HTTPError as exc:
            log.warning("gemini transport error %s: %s", model, type(exc).__name__)
            raise GeminiError(f"{model}: {type(exc).__name__}") from exc
        if resp.status_code == 200:
            try:
                return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError, ValueError) as exc:
                raise GeminiError(f"{model}: unexpected response shape") from exc
        status = resp.status_code
        log.warning("gemini error %s key#%d: HTTP %s", model, self._keys.index(key) + 1, status)
        now = time.monotonic()
        if status in _COOLDOWN_STATUSES:
            self._cooling_until[(model, key)] = now + _COOLDOWN_S
        if status in _BAD_KEY_STATUSES and len(self._keys) > 1:
            for m in self._models:
                self._cooling_until[(m, key)] = now + _BAD_KEY_COOLDOWN_S
            raise GeminiError(f"{model}: HTTP {status} on key #{self._keys.index(key) + 1}")
        error = GeminiError if status in _RETRYABLE else _Fatal
        raise error(f"{model}: HTTP {status}")
