# Night Watch — what we built, how it works, what runs live

Real-time fraud decision service for the RUET CSE Fest 2K27 AI Hackathon (Mission 01).
Public service: <https://night-watch-jcsv.onrender.com> (`GET /health`, `POST /decide`).
Code: <https://github.com/IsTu25/ruet_hackathon>.

## 1. One-paragraph summary

A bank streams events (logins, SIM swaps, transfers, card payments, …) for a "night". For every
event our service answers **once, deterministically, within 8 s**: approve / hold / decline (or ACK
for non-money events), with reason codes, matched rule ids, freeze actions, the facts the rules read,
the new balance and a plain-English explanation. The fraud rules arrive **as English sentences**
and can change mid-night. **The AI's only job is turning each English rule into an exact JSON
condition.** Everything that decides money, order and fraud verdicts is ordinary, tested Python.

## 2. The pipeline

```
 POST /decide (raw bytes)
   │
   ▼  A  service.py    parse JSON ourselves (never FastAPI's automatic 422) → 400 MALFORMED_JSON
   ▼  A  validation.py every §8.4 check → 400 MISSING_FIELD / INVALID_FIELD / UNKNOWN_TYPE /
   │                   UNKNOWN_SESSION / UNKNOWN_ACCOUNT   (nothing stored, seq not consumed)
   ▼  A  sequencer.py  per-night reorder buffer: out-of-order → wait, duplicates → same answer
   │                   (409 PAYLOAD_MISMATCH if payload differs), lost seq → skip after
   │                   gap_timeout_ms, late copy → 409 STALE_SEQ.  try/finally: one crash never stalls a night
   ▼  A  pipeline.py   §10.2 money pipeline:
   │      1 money-in → credit, APPROVE            4 RULE ENGINE  ◄── Person B ──┐
   │      2 account frozen → DECLINE              5 HOLD over hourly capacity → APPROVE
   │      3 balance too low → DECLINE             6 DECLINE + freeze rule → FREEZE action
   │                                              7 APPROVE debits / HOLD reserves / verdict settles
   │                                                                              │
   │   RULES_UPDATE / SESSION_START ──► compiler.compile(English ruleset) ────────┤
   ▼                                                                              │
 JSON response (200) ◄───────────────────────────────────────────────────────────┘

 Person B's engine (called by step 4):
   English rule ─► [compiler] ─► JSON condition ─► [facts + features] ─► [evaluator] ─► decision
                    regex + Gemini                 from the night's history         priority order, stop rules
```

### 2.1 Person A — "the bank" (HTTP, order, money)
`main.py`, `service.py`, `validation.py`, `session.py`, `sequencer.py`, `ledger.py`, `pipeline.py`,
`tools/replay.py`. Handles validation, concurrency across simultaneous nights, out-of-order and
duplicate delivery, the ledger (balances, holds, hold capacity, freezes, analyst verdicts) and the
response shape. After a whole-project review it also enforces resource limits (request body ≤ 1 MB,
reorder buffer ≤ 10 000 seqs ahead, idle nights evicted after 6 h so a 48 h grading run fits in RAM),
survives a crashing compiler or rule engine (falls back to the ruleset default so the ledger stays
consistent) and pins dependency versions (`requirements.txt`).

### 2.2 Person B — "the brain" (rules, facts, Gemini)
| Module | What it does |
|---|---|
| `app/compiler/outcome.py` | Reads **decision, reason, freeze, stop** from the rule's English by regex on the fixed words ("decline it", "as an account takeover", "freeze the account", "don't check any further rules"). Quoted text is ignored so a memo like `"hold it"` can't confuse it. **No AI.** |
| `app/compiler/prompt.py` | Builds the Gemini prompt from the keyword table (`keywords.py`), so the prompt can't drift from the code. Rules: translate literally, add nothing, keep undefined names (`f.failed_logins_40m`) instead of rounding to a defined one. |
| `app/compiler/gemini.py` | Gemini REST client. Models: `gemini-3.5-flash`, then `gemini-flash-lite-latest` (`gemini-2.5-flash` is 404 for our key). A slow model is hedged by the other one after 1.8 s; thinking is off (lite models get no `thinkingConfig`). **Key pool** (`GEMINI_API_KEYS=k1,k2,…`): lanes interleave models and keys; a lane that answers 404/429 cools down for 60 s, a bad key (401/403) is skipped for an hour when other keys exist. |
| `app/compiler/validate.py` | Checks the returned condition (operators, value types, nesting ≤ 5) and **cross-checks it against the text**: every number said must appear in the condition (as a value or inside a fact name like `f.out_count_10m`), every number in the condition must be said, every `"quoted string"` must be a value. A mismatch → retry that rule once → drop it. |
| `app/compiler/compiler.py` | One Gemini call per ruleset (enabled, uncached rules only); cache by rule text; identical texts from concurrent nights share one call; at most 3 Gemini calls in flight across all nights; an API error (429/503) retries the whole batch once instead of fanning out per rule (saves quota); a 5 s cap; **never raises** — worst case the new ruleset runs on its default. |
| `app/compiler/seed.py` | The three Night 0 rule texts pre-compiled (no AI call needed). Each is tested against its own text. |
| `app/features.py` | All 61 `f.*` keywords as one declarative table + one generic engine (windows with both ends included, "current event also counts", strict key matching, distinct counts where `"7"`, `7` and `true` differ, "latest event" lookups with no fallback). |
| `app/facts.py` | `event.<path>` lookup (null → missing, `""` present) and the 8 built-ins (`account.balance`, `txn.hour` in Dhaka time, `counterparty.is_new`, `…first_seen_days`, `…confirmed_fraud`, `…mins_since_beneficiary_add`, …), memoised per event. |
| `app/evaluator.py` | All 10 operators with strict types (a boolean is never a number; missing or wrong type → false, even for `neq`/`not_in`; `not` flips it), `all`/`any`/`not`, priority-then-id ordering, stop rules, `facts_read`. When several rules match, the strictest decision wins (DECLINE > HOLD > APPROVE); per the organizers' clarification `reason_codes` come only from matched rules **with that winning decision**, while `matched_rules` lists every match. |

## 3. Worked example — Night 0 (P-03), seq 6

Rules in force (from the RULES_UPDATE at seq 5), in plain English:

> *"If the customer has failed to log in 2 or more times in the 45 minutes before this event, and
> their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover,
> and keep checking the rest."*

1. **Outcome by regex** → `HOLD`, reason `ACCOUNT_TAKEOVER`, freeze `false`, stop `false`.
2. **Condition by Gemini** (or the seed) →
   ```json
   {"all": [{"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]}
   ```
3. **Cross-check**: text says 2, 45, 60 → condition has 2, `…45m`, 60. ✔ No extra numbers. ✔
4. **Facts from history** at seq 6 (transfer of 15 000 Taka at 23:20): two failed logins
   (22:40, 23:03) in the last 45 min → `f.failed_logins_45m = 2`; SIM swap at 23:05 →
   `f.mins_since_sim_swap = 15`; first payment to this payee → `counterparty.is_new = true`.
5. **Evaluate**: both leaves true → rule `R-ATO-03` matches; the earlier rule `R-ATO-02`
   (needs amount ≥ 50000 *or* an outgoing payment in 10 min) does not.
6. **Pipeline**: HOLD uses one of 5 hourly analyst slots, reserves 15 000 → balance 65 000.

Response (field-for-field what the grader expects):
```json
{"decision": "HOLD", "reason_codes": ["ACCOUNT_TAKEOVER"], "matched_rules": ["R-ATO-03"],
 "actions": [], "balance_after": 65000,
 "facts": {"f.mins_since_sim_swap": 15, "counterparty.is_new": true,
           "f.out_count_10m": 0, "f.failed_logins_45m": 2},
 "explanation": "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, …"}
```
Note the interesting parts: seq 3 and 4 arrive **out of order** (the sequencer waits and answers
both), and `f.failed_logins_45m` counts logins from **before** the rule that reads it existed.

### Example of the "translate literally" guard
*"…failed to log in 3 or more times in the **40** minutes before…"* — 40 is not a defined window.
The compiled rule keeps `f.failed_logins_40m`, which reads as **missing**, so it never matches
(as the spec requires). If the model had rounded it to `f.failed_logins_45m`, the cross-check would
reject it because the text says 40 but the condition says 45.

## 4. What the AI does — and does not do

| | AI (Gemini) | Plain code |
|---|---|---|
| English → condition tree | **yes** (one call per new ruleset) | validated and cross-checked by code |
| Decision / reason / freeze / stop of a rule | no — regex | ✔ |
| Computing facts and features | no | ✔ |
| Evaluating rules, ordering, stop | no | ✔ |
| Money, holds, freezes, ordering of events, idempotency | no | ✔ |
| Explanation text in the response | no — built from the facts | ✔ |

The AI is deliberately boxed in: if it is wrong, slow or down, **the service still answers** — a
rule it can't translate is dropped (logged as a warning), the night continues, and the answers for
every event stay deterministic. Gemini output is never trusted without the validator and the
number/quote cross-check.

## 5. What works live — honest status

Verified on **2026-12-10**:

| Feature | Status | Evidence |
|---|---|---|
| `GET /health` on Render | ✅ live | HTTP 200 `{"status":"ok"}` |
| Night 0 replay against the public Render URL | ✅ live, 7/7 events match field-for-field | `python tools/replay.py Night_Watch_Night_0.json https://night-watch-jcsv.onrender.com` |
| Validation errors, out-of-order, duplicates, stale seq, ledger, holds, freezes, verdicts, resource limits | ✅ covered by tests + the replay | `pytest` — 369 passed, 2 skipped, 97 % coverage (the 2 skips are live-Gemini tests that need a key) |
| Features / facts / evaluator for every keyword | ✅ one or more tests per keyword | `tests/test_features.py`, `test_facts.py`, `test_evaluator.py` |
| Night 0 rules compiled **without** AI | ✅ live (seeded cache) | `app/compiler/seed.py` |
| **Gemini compiling a new, unseen rule** | ⚠️ works, but depends on quota | Live tests passed against real Gemini (Night 0 texts and paraphrases: social-engineering rule, undefined 40-minute window kept literal, card-count rule picked `f.card_cnt_5m`). The free-tier key returned HTTP 429 after heavy testing. Mitigations now in the code: seeded Night 0 rules, shared in-flight compiles, a 3-call global limit, a key pool and 60 s model cool-downs. If every lane is exhausted, unseen rules are dropped and the night runs on the default. A paid key (or several free ones in `GEMINI_API_KEYS`) on Render is still recommended. |
| Rule compilation for paraphrases beyond our samples | ⚠️ only a handful tested | The cross-check catches wrong numbers/strings, not a wrong operator choice (e.g. `gt` vs `gte`); the prompt covers the §1.7 conventions but hidden rulesets are untested. |
| Own rule parser instead of AI | ❌ not built | Judged too risky: wrong parses would pass silently. Considered and rejected; see `README.md` assumptions. |
| Security / code review | ✅ done by the team (ECC python-reviewer and a whole-project security pass) | Findings fixed: request-size and reorder-buffer limits, idle-night eviction, pinned dependencies. The API key lives in an env var, is sent as a header, and is never logged or committed. |

## 6. Credits — tools, data and code we used

- **Spec & data:** the organisers' *Night Watch Problem Statement*, *Rule Language* and
  `Night_Watch_Night_0.json` (the example night we replay).
- **Language / runtime:** Python 3.12, **FastAPI** + **uvicorn**, **httpx** (Gemini REST calls),
  `asyncio`.
- **AI model:** **Google Gemini** (`gemini-3.5-flash`, fallback `gemini-flash-lite-latest`) via the
  Gemini API — used only to translate English rule conditions to JSON.
- **Testing:** pytest, pytest-asyncio, pytest-cov, ruff (lint).
- **Deploy:** **Render** free web service (auto-deploys `main`), UptimeRobot `/health` pings.
- **AI coding assistant:** **Claude Code** (Anthropic) helped write and review code and tests for
  both team members. Person A worked test-first (red/green evidence in `.claude/tdd/person-a.tdd.md`
  and the commit messages); design decisions are recorded in `.claude/plans/night-watch.plan.md`.
- **Our own code:** everything under `app/`, `tools/`, `tests/`, written by the two team members
  (Person A: bank side, Person B: rule engine side; each reviewed the other's work and the whole repo) with the assistant above. No third-party
  fraud/rule-engine libraries were used.

## 7. Reproduce it

```bash
make setup                                   # venv + dependencies
make test                                    # pytest + coverage (no network, no key needed)
GEMINI_API_KEY=… make run                    # http://localhost:8000
python tools/replay.py Night_Watch_Night_0.json http://localhost:8000
python tools/replay.py Night_Watch_Night_0.json https://night-watch-jcsv.onrender.com
```
Environment: `GEMINI_API_KEY` (or comma-separated `GEMINI_API_KEYS` for a key pool), optional
`GEMINI_MODEL` (Render sets `gemini-3.5-flash`). Deployed from `render.yaml`; Render auto-deploys `main`.

## 8. Suggested demo script (≈ 3 min)

1. *(20 s)* The problem: rules arrive as English and change mid-night.
2. *(40 s)* Show the pipeline diagram (§2) — point out the AI box is the only AI.
3. *(60 s)* Run the Night 0 replay against the Render URL; walk through seq 6 (§3): HOLD,
   `R-ATO-03`, the facts, balance 65 000.
4. *(30 s)* Show a "literal" case: the 40-minute rule stays unmatched; explain the cross-check.
5. *(30 s)* Be explicit about limits (§5): unseen rules need a working Gemini key; Night 0 runs
   even without one thanks to the seeded rules; no rule parser of our own.
