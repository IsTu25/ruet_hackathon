PY ?= python3.12
VENV := .venv
BIN := $(VENV)/bin

.PHONY: setup test run replay

setup:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -q -r requirements-dev.txt

test:
	$(BIN)/pytest -q --cov=app --cov-report=term-missing

run:
	set -a; [ -f .env ] && . ./.env; set +a; $(BIN)/uvicorn app.main:app --port 8000 --workers 1

replay:
	$(BIN)/python tools/replay.py Night_Watch_Night_0.json $${URL:-http://localhost:8000}
