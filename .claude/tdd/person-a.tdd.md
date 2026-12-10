# TDD evidence — Person A (HTTP, order, money)

**Source plan**: [.claude/plans/night-watch.plan.md](../plans/night-watch.plan.md) (v4 binding) · workflow: [docs/WORKFLOW.md](../../docs/WORKFLOW.md)
**Runner**: `.venv/bin/pytest -q` (pytest + pytest-asyncio, Python 3.12)

## User journeys
- As the grader, I send any malformed or inconsistent event and get exactly the §8.4 error, with no state change.
- As the grader, I deliver a night's events late, twice, out of order or never, and get one deterministic answer per seq.
- As the bank, every money event moves balances exactly as §10.1–10.5 say, whatever the rule engine does.
- As the bank, a broken or slow rule compiler / rule engine never stalls or corrupts a night.

## Task report (RED → GREEN, all commits on the task branches)
| Task | RED evidence | GREEN evidence |
|---|---|---|
| §8.4 validation | `1a0f09d` 84 failed (NotImplementedError) | `7e9f849` 84 passed |
| Sequencer | `baa08d9` 13 failed (Sequencer missing) | `cecbbb1` 13 passed ×3 |
| Ledger + pipeline | `9499157` 8 failed, 15 errors | `f1e7e4d` 134 passed (suite) |
| Review hardening | `6c1e5cd` 5 failed | `26a2c31` 142 passed ×3, ruff/mypy/bandit clean |

Note: in the hardening round, `test_new_session_must_start_at_seq_1` was itself wrong at RED
(the fixture's own `seq: 1` overrode `seq=2`). Corrected; re-verified RED with the app fix stashed
(1 failed), GREEN with it.

## Guarantees
| # | What is guaranteed | Test |
|---|---|---|
| 1 | Every event type validates; each §8.4 400 code for missing/null/wrong-type/enum/timestamp/bool-as-int | `tests/test_validation.py` |
| 2 | `type` checked first; nested JSON → 400 not 500; raw-body parsing (no FastAPI 422) | `test_hardening.py`, `test_api.py` |
| 3 | Out-of-order processed in seq order; duplicates (answered/buffered/in-flight) share one answer; mismatch → 409 | `test_sequencer.py` |
| 4 | Gap timeout gives up all missing seqs at once; late copy → STALE_SEQ; in-flight seq never skipped; old timer never cuts a new gap | `test_sequencer.py` |
| 5 | Handler crash answers that seq and the night continues; client disconnect never loses an event | `test_sequencer.py` |
| 6 | Money in credits even frozen; frozen/insufficient declines without rules; HOLD reserves; capacity per Dhaka hour, never returned | `test_ledger.py`, `test_pipeline.py` |
| 7 | Freeze action; FRAUD releases, LEGIT captures (+INTERNAL credit); repeated verdict no-op; approved INTERNAL credits now | `test_ledger.py`, `test_pipeline.py` |
| 8 | Rulesets always ACK; compiler crash or hang (deadline) → new default; rule-engine crash → default + money still applied | `test_pipeline.py`, `test_hardening.py` |
| 9 | Nights with identical accounts are isolated (freeze, capacity); 30 shuffled requests over 3 nights in < 8 s, balances exact | `test_hardening.py` |

## Coverage and gaps
- Person A modules 97–100 % line coverage (`pytest --cov=app`).
- Not yet covered: Night 0 end-to-end replay — needs Person B's facts/features/evaluator (merge #1).

## Cycle: code-reviewer LOW finding (CancelledError)

| Stage | Commit | Evidence |
|---|---|---|
| RED | c474a7f | `pytest tests/test_hardening.py` → 1 failed: compiler raising `CancelledError` left the waiting TRANSFER hung |
| GREEN | 3d6a1c8 | `pytest -q` → 143 passed, 57 skipped (x3); ruff clean; mypy clean (7 files) |
| Merge | 43907cd | `a/review-fixes` → `main`; local replay of Night 0: 6/7 (seq 6 needs Person B's facts/features/evaluator) |

Guarantee: a spurious `CancelledError` from the compiler or handler falls back (empty ruleset / 500 for that seq) and the night keeps draining; real cancellation of the drain task (`task.cancelling()`) still propagates.

## Cycle: merge of Person B (sbh) + whole-project ECC pass (2026-12-10 ~19:30-19:45)

| Stage | Commit | Evidence |
|---|---|---|
| ECC review of `sbh` | - | code-reviewer (spec vs PDF): APPROVE, 0 C/H/M. python-reviewer: 3 HIGH (Gemini load), 6 MEDIUM |
| RED | 430d99a | `pytest tests/test_compiler_load.py` -> 5 failed (batch starves fallback, 8 parallel retries, duplicate concurrent calls, bad default drops rules, unretrieved hedge exception) |
| GREEN | 2e6ca7c | 346 passed x3; mypy 11 -> 0 errors, no ignores. H1 (60% batch cap) tried and reverted: live replays dropped rules |
| Merge | 43ff340 | `review/sbh` -> main; live Night 0 replay 7/7 when Gemini answers (503/429 from Gemini seen under repeated runs) |
| e2e | 2bb3aca | Night 0 end-to-end test enabled (FakeCompiler): 7 passed; Person A placeholder backlog removed |
| ECC security-reviewer | - | 0 CRITICAL, no secrets in git; HIGH: unbounded memory from unauthenticated callers |
| RED | (test: resource limits) | 3 failed: 1.1 MB body parsed, seq 1e6 buffered, no idle eviction |
| GREEN | this commit | 351 passed x3, mypy + ruff clean; deps pinned (fastapi 0.166.0, uvicorn 0.56.0, httpx 0.29.0) |

Known gaps: 2 live-Gemini tests skip without a key; ruff E501 (long lines) left as style-only; Gemini free tier
(503/429) is the main runtime risk; gap_timeout_ms and rule counts are not capped because the spec defines them.
