"""Minimal async Gemini REST client (Person B). Verified with the team key on 2026-12-10:
gemini-2.5-flash answers in ~1 s; newer models returned 503 (high demand)."""

import logging
import os

import httpx

from app.constants import DEFAULT_GEMINI_MODEL, FALLBACK_GEMINI_MODEL

log = logging.getLogger("night_watch.gemini")
_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_RETRYABLE = {429, 500, 503}


class GeminiError(Exception):
    pass


class GeminiClient:
    def __init__(self, api_key: str | None = None, models: tuple[str, ...] | None = None) -> None:
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        primary = os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self._models = models or tuple(dict.fromkeys((primary, FALLBACK_GEMINI_MODEL)))
        self._http = httpx.AsyncClient()

    async def generate_json(self, system: str, user: str, timeout_s: float) -> str:
        """Return the model's JSON text. Tries each model once; raises GeminiError on failure."""
        if not self._api_key:
            raise GeminiError("GEMINI_API_KEY is not set")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        }
        headers = {"x-goog-api-key": self._api_key}
        last_error = "no model tried"
        for model in self._models:
            try:
                resp = await self._http.post(
                    _URL.format(model=model), json=body, headers=headers, timeout=timeout_s
                )
            except httpx.HTTPError as exc:
                last_error = f"{model}: {type(exc).__name__}"
                log.warning("gemini transport error %s", last_error)
                continue
            if resp.status_code == 200:
                try:
                    return resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                except (KeyError, IndexError, ValueError) as exc:
                    raise GeminiError(f"{model}: unexpected response shape") from exc
            last_error = f"{model}: HTTP {resp.status_code}"
            log.warning("gemini error %s", last_error)
            if resp.status_code not in _RETRYABLE:
                break
        raise GeminiError(last_error)
