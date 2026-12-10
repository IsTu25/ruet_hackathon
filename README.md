# ruet_hackathon — Night Watch

Real-time fraud rule engine for the RUET CSE Fest 2K27 AI Hackathon (Mission 01).
`GET /health`, `POST /decide`. Python 3.12 · FastAPI · Gemini (rule compiler) · Render.

- Team workflow (who does what, timeline, git rules): [docs/WORKFLOW.md](docs/WORKFLOW.md)
- Demo write-up (pipeline, examples, what works live, credits): [docs/DEMO.md](docs/DEMO.md)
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

## Rule engine assumptions (Person B)
- A rule's outcome (decision, reason, freeze, stop) is read from its English by regex; Gemini only produces the `when` condition, which is validated and cross-checked against the text's numbers and quoted strings. A rule that fails is retried once, then dropped; a ruleset is never answered with 422.
- Several matching rules (confirmed by the organizers): the strictest decision wins (DECLINE > HOLD > APPROVE); `reason_codes` come only from matched rules with that winning decision, in evaluation order, deduplicated (`NONE` dropped when a fraud reason is present); `matched_rules` lists every matched rule.
- Duplicates (confirmed): same `session_id`, `seq` and payload, except `received_at` may differ.
- Keywords the table does not define (e.g. `f.failed_logins_40m`) keep their literal name and read as missing.
- Gemini models: `gemini-3.5-flash`, then `gemini-flash-lite-latest` (override the first with `GEMINI_MODEL`; `gemini-2.5-flash` is 404 for the team key); thinking is off (lite models get no thinkingConfig); a slow model is hedged after 1.8 s. Free-tier quota is small: enable billing for the contest if possible.
