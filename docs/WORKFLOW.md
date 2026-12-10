# Night Watch — 2-person workflow (10 Dec, 18:30 → 22:00 BST)

Full spec decisions: [.claude/plans/night-watch.plan.md](../.claude/plans/night-watch.plan.md).

## Who owns what (no shared files except the frozen contracts)

| | **Person A — "The Bank" (HTTP, order, money)** | **Person B — "The Brain" (rules, facts, Gemini)** |
|---|---|---|
| Files | `app/main.py`, `app/service.py`, `app/validation.py`, `app/session.py`, `app/sequencer.py`, `app/ledger.py`, `app/pipeline.py`, `tools/replay.py`, `render.yaml` | `app/facts.py`, `app/features.py`, `app/evaluator.py`, `app/compiler/*` |
| Tests | `tests/test_validation.py`, `test_sequencer.py`, `test_ledger.py`, `test_pipeline.py`, `test_api.py` | `tests/test_facts.py`, `test_features.py`, `test_evaluator.py`, `test_compiler.py` |
| Marks mostly earned | Validation 7, Concurrency 12, Out-of-order 12, Idempotency 9, Ledger 10, Isolation 6 | Facts & features 18, Rule engine 14, (Consequences 12 shared) |

**Frozen contracts** (change only after telling the other person): `app/models.py`, `app/constants.py`, `app/errors.py`, `app/timeutil.py`.

### The contract between A and B
```python
# B provides — A calls these from pipeline.py
compiler: RuleCompiler            # await compiler.compile(raw_ruleset) -> CompiledRuleset; NEVER raises
                                  # (failed rules are dropped). A always answers ACK — never 422.
make_lookup(ctx: FactContext)     # -> Callable[[str], Any]; returns MISSING when absent; memoised per event
evaluate(ruleset, lookup)         # -> EvalResult(decision, reason_codes, matched_rules, freeze)
facts_read(ruleset)               # -> tuple[str, ...] built-ins/features read by enabled rules (for "facts")

# A provides — B reads
FactContext(event, history, available_balance, confirmed_fraud_payees)
StoredEvent(seq, type, ts, body)  # history = processed events before this one, seq order
```
Until B is done, A uses `tests/fixtures/night0_rules.py::FakeCompiler` (Night 0 rules hard-coded);
until A is done, B tests with hand-built `FactContext`s. Nobody waits for anybody.

## Binding rules from plan v4 (read before coding)
| # | Rule | Owner |
|---|---|---|
| 21 | Valid `SESSION_START` / `RULES_UPDATE` → always 200 ACK, never 422. New ruleset JSON is always adopted; uncompilable rules are dropped. | A (pipeline) + B (compiler) |
| 22 | Outcome (decision, reason, freeze, stop) parsed by **regex** from the fixed §1.7 words; Gemini only produces the `when` condition. | B |
| 23 | Cross-check each condition against its text: every number (as value or inside a fact name like `f.out_count_10m`) and every quoted string must match. Reject → retry that rule → drop. | B |
| 24 | Gemini: 1 call per ruleset (enabled + uncached) → per-rule retry → `flash` → `flash-lite`; all within 5 s. Check quota in AI Studio. | B |
| 25 | Sequencer `try/finally`: every future resolves and `next_seq` advances even if the handler throws. | A |
| 26 | One test per feature keyword; copy the spec table exactly (near-duplicate names, keys, include-current). | B |
| 28 | If late: deploy → Night 0 green → deterministic modules → compiler hardening → extra nights → coverage (drop first). | both |

## Timeline

| Time | Person A | Person B | Sync |
|---|---|---|---|
| 18:30–18:45 | Pull skeleton, `make setup`, create Render service from repo, deploy skeleton (`/health`) | Pull skeleton, `make setup`, read keyword table again | **Skeleton deployed = Render risk gone** |
| 18:45–19:30 | `validation.py` (all §8.4 400s) | `features.py` (declarative table, all features) | |
| 19:30–20:15 | `session.py` + `sequencer.py` (ooo, dupes, gap, STALE) | `facts.py` (built-ins) + `evaluator.py` | **20:15 merge #1**: replay Night 0 with FakeCompiler |
| 20:15–21:00 | `ledger.py` + `pipeline.py` (§10.2, verdicts, freeze, capacity, always-ACK rulesets) | `compiler/`: regex outcome, prompt from `keywords.py`, Gemini call, cross-check, cache | |
| 21:00–21:20 | Extra test nights (freeze, verdict, capacity, INTERNAL, gap loss, handler crash) | Paraphrase tests for compiler; wire real compiler | **21:20 merge #2**: real Gemini, replay local |
| 21:20–21:40 | Deploy to Render, replay against public URL, UptimeRobot | `/ecc:python-review` + `/ecc:security-scan` on everything | |
| 21:40–21:50 | Fix HIGH issues | Fix HIGH issues | **21:50 code freeze** |
| 21:50–22:00 | Final deploy check, submit form (URL, repo, video link) | Repo public/shared, README assumptions | **22:00 lock** |

If behind schedule at 21:00: drop extra test nights first, never drop the deploy.

## Git rules
- `main` always deployable (Render auto-deploys it). Never push broken tests to `main`.
- Branches: `a/<topic>` and `b/<topic>`, short-lived (≤ 45 min). Merge via PR or fast-forward after `pytest -q` is green.
- `git pull --rebase origin main` before starting each block and before merging.
- Touching a frozen contract file → tell the other person first, separate tiny commit.
- Commit format: `feat: …`, `fix: …`, `test: …` (`/ecc:prp-commit` can write them).
- `.env` never committed; Render gets `GEMINI_API_KEY` in its dashboard.

## ECC per block (each person runs Claude Code in their own clone)
1. Start a module: `/ecc:tdd-workflow` (tests first from the plan's "Exact semantics" section).
2. Before merging: `/ecc:python-review` (or `/ecc:code-review`) on your diff.
3. Before 21:50: `/ecc:security-scan` once on the whole repo.
4. Build broken: `/ecc:build-fix`.

## Definition of done
- `pytest -q` green, coverage ≥ 80 % (`make test`)
- `python tools/replay.py Night_Watch_Night_0.json <url>` → all checks pass, locally and on Render
- `/health` reachable on Render, UptimeRobot pinging every 5 min
