# ruet_hackathon — Night Watch

Real-time fraud rule engine for the RUET CSE Fest 2K27 AI Hackathon (Mission 01).
`GET /health`, `POST /decide`. Python 3.12 · FastAPI · Gemini (rule compiler) · Render.

- Team workflow (who does what, timeline, git rules): [docs/WORKFLOW.md](docs/WORKFLOW.md)
- Spec decisions and assumptions: [.claude/plans/night-watch.plan.md](.claude/plans/night-watch.plan.md)

## Run locally
```bash
make setup                 # venv + deps
cp .env.example .env       # put GEMINI_API_KEY in it
make test                  # pytest + coverage
make run                   # http://localhost:8000
make replay                # Night 0 against localhost (URL=https://... for Render)
```

## Layout
| Path | Owner | What |
|---|---|---|
| `app/models.py`, `constants.py`, `errors.py`, `timeutil.py` | shared (frozen) | contracts |
| `app/main.py`, `service.py`, `validation.py`, `session.py`, `sequencer.py`, `ledger.py`, `pipeline.py` | A | HTTP, order, money |
| `app/facts.py`, `features.py`, `evaluator.py`, `compiler/` | B | rules, facts, Gemini |
| `tools/replay.py` | both | replay a night and diff every graded field |
