import json
from pathlib import Path

import httpx
import pytest

from app.main import app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def night0() -> dict:
    return json.loads((ROOT / "Night_Watch_Night_0.json").read_text())
