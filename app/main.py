"""HTTP layer (Person A). Raw-body parsing on purpose: FastAPI's own 422 must never reach the grader."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("night_watch")

app = FastAPI(title="Night Watch", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request) -> JSONResponse:
    raw = await request.body()
    try:
        status, body = await service.decide(raw)
    except NotImplementedError as exc:
        log.warning("not implemented yet: %s", exc)
        return JSONResponse(status_code=501, content={"error": "NOT_IMPLEMENTED"})
    except Exception:  # last resort: log with context, never leak internals
        log.exception("unhandled error on /decide")
        return JSONResponse(status_code=500, content={"error": "INTERNAL"})
    return JSONResponse(status_code=status, content=body)
