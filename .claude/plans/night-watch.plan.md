# Plan: Night Watch — real-time fraud rule engine

**Source**: `Night_Watch_Problem_Statement.pdf`, `Night_Watch_Rule_Language.pdf`, `Night_Watch_Night_0.json`
**Complexity**: Large (≈4 h, whole contest window)
**Stack**: Python 3.12 · FastAPI · uvicorn (1 worker) · asyncio · Gemini Flash (free tier) · pytest
**Deploy**: Render free web service + UptimeRobot `/health` ping every 5 min · repo `github.com/IsTu25/ruet_hackathon`

## Summary
One HTTP service (`GET /health`, `POST /decide`) that keeps per-night state in memory, puts each
night's events back into `seq` order, compiles English rules into exact JSON conditions with Gemini,
evaluates them against facts/features computed from the night's history, and runs the bank's
7-step money pipeline. Every event gets one deterministic synchronous answer within 8 s.

## Patterns to Mirror
Greenfield: no existing code. Conventions set here:
| Category | Convention |
|---|---|
| Naming | `snake_case` modules per domain (`sequencer.py`, `ledger.py`); constants `UPPER_CASE` in `app/constants.py` |
| Errors | Validation raises `ApiError(status, code)`; one handler in `main.py` returns `{"error": code}` |
| Data | Events/responses are frozen dataclasses or plain dicts never mutated after storing; session state mutated only under the session lock (deliberate exception to immutability: it is the ledger) |
| Logging | `logging` INFO per event: session, seq, type, decision, latency; WARNING on compile failure/gap skip. Never log the API key |
| Tests | `tests/test_<module>.py`, pytest + pytest-asyncio + httpx `ASGITransport`, AAA style |

## Files to Create
| File | Purpose |
|---|---|
| `app/main.py` | FastAPI app, routes, error handler |
| `app/constants.py` | event types, enums, required fields per type, timeouts |
| `app/errors.py` | `ApiError` |
| `app/validation.py` | §8.4 400 checks |
| `app/session.py` | `Session` state + in-memory registry |
| `app/sequencer.py` | reorder buffer, gap timer, duplicates, STALE_SEQ |
| `app/ledger.py` | balances, reservations, freezes, hold capacity, verdicts |
| `app/pipeline.py` | §10.2 steps 1–7, response building, explanation |
| `app/facts.py` | built-in facts (`account.*`, `txn.*`, `counterparty.*`) + `event.*` lookup |
| `app/features.py` | declarative feature table + generic window engine |
| `app/evaluator.py` | condition evaluation, rule ordering, stop |
| `app/compiler/keywords.py` | keyword set (event fields, built-ins, features) for prompt + validation |
| `app/compiler/prompt.py` | system prompt: grammar, §1.7 conventions, keyword table, examples |
| `app/compiler/gemini.py` | Gemini client (env `GEMINI_API_KEY`, `GEMINI_MODEL`), JSON mode, timeout |
| `app/compiler/compiler.py` | parallel per-rule compile, schema check, cache by text, 422 path |
| `tests/…` | unit + integration tests per module |
| `tools/replay.py` | replay a night JSON (waves, ooo concurrency) against a URL, diff field-by-field |
| `requirements.txt`, `render.yaml`, `.env.example`, `README.md` | run + deploy |

## Review fixes (plan v2, checked against both PDFs + Night 0)
1. **`counterparty.first_seen` may be `null`** — key required, value nullable (like `memo`). Only *absent* → `MISSING_FIELD`. Non-null must be `YYYY-MM-DD` else `INVALID_FIELD`.
2. **Strict validation of every nested block**: customer (`segment`, `age_band` enums), counterparty, beneficiary, merchant (`id/category/country`), config (`accounts`, `rules`, ints). `amount` must be JSON int (`15000.0` and `true` → `INVALID_FIELD`).
3. **Gap timer only for seqs never received.** A received seq still being processed (e.g. a slow `RULES_UPDATE` compile) is never skipped.
4. **8 s budget**: worst case = 1.5 s gap wait + compile of the preceding `RULES_UPDATE` + own work → compile cap lowered to **5 s** (was 6.5 s).
5. **"Latest event" features** (`f.last_memo`, `f.last_out_memo`, `f.last_reset_method`, `f.new_device`): take the single latest matching event, then its field; if that field is absent/null → missing (do **not** fall back to an older event). `""` is present.
6. **Feature key missing on current event → `null` even for count features** (e.g. `f.card_30m` on a TRANSFER, `f.dev_*` on MFS_CASHOUT which has no `device_id`).
7. **`counterparty.confirmed_fraud` is `false`, not `null`**, on a TRANSFER to an unconfirmed payee; `null` on non-transfers.
8. **Compiler prompt must forbid "helpful" extras** (Street Tip §1.6): translate literally, even when the reason code/memo suggests otherwise. Gemini `response_schema` cannot express the recursive condition → use JSON mode + our own validator. Model name via `GEMINI_MODEL` env (free-tier names change).
9. **Replay tool waves**: `seq` deliveries are sent one at a time awaiting the reply; an `ooo` block is sent concurrently in `order` with ≤100 ms stagger. Night metadata (`path`, `saved_*`, `night_taka`) is ignored.
10. **Missing input: `Night Watch Participant Guidelines`** (named in the Problem Statement as required reading: conduct + submission form). Not in the repo — must be read before submitting. The submission also needs an **explanation video** (tie-breaker only).

## Final review fixes (plan v3)
11. **CRITICAL — no FastAPI auto-validation on `/decide`.** A pydantic body model makes FastAPI answer its own `422` for bad input, which the grader counts as a failure. Read the raw body (`await request.body()`), `json.loads` it ourselves, and return only our own 400/409/422 codes.
12. **Gemini free-tier rate limits (requests per minute)**: one call **per ruleset** (not per rule), containing only rules that are enabled and not already cached; return a JSON array keyed by rule id. On HTTP 429, back off and retry only while still within the 5 s cap.
12b. **Measured with the key (2026-12-10)**: `gemini-2.5-flash` → 200 in ~1.0 s; `gemini-3.8-flash` and `gemini-flash-latest` → 503 "high demand". Default `GEMINI_MODEL=gemini-2.5-flash`, fall back to `gemini-2.5-flash-lite` on 503/429.
13. **Disabled rules are not compiled** (they are "skipped completely"), which saves time and quota.
14. **Undefined keywords stay undefined.** "failed logins in the 40 minutes before" must compile to `f.failed_logins_40m` (not in the table, so it reads as missing), never be rounded to `_45m`. Same for any count or risk score the table lacks. Prompt + validator enforce it.
15. **Gap expiry gives up every missing seq below the lowest buffered seq at once** (two lost events in a row ≠ 3 s wait). A late copy of any of them → 409 `STALE_SEQ`.
16. **Duplicate of an in-flight seq** (received, being processed, not yet answered) awaits the same future, exactly like a buffered one.
17. **Envelope validation**: missing `session_id`/`seq`/`type`/`ts`/`received_at` → `MISSING_FIELD` (a missing `type` is not `UNKNOWN_TYPE`); `seq` must be int ≥ 1; both timestamps strictly parsed.
18. **Response shapes per path**:
    - money-in, step 2, step 3: `balance_after` + `explanation`, `matched_rules: []`, `actions: []`, no `facts`.
    - rule engine with no match: `decision = default.decision`, `reason_codes = [default.reason]`, `matched_rules: []`; a HOLD from the default still goes through step 5 and uses up hold capacity.
    - live ruleset empty (failed SESSION_START): `facts: {}`.
19. **Render free tier = 0.1 CPU / 512 MB**: feature scans stay linear per event over one night's history (small); no heavy dependencies.
20. **Consistency**: `reason_codes` rule is the one below (line in Pipeline §4 now points here).

## Plan v4 — external review folded in (BINDING: supersedes anything above that conflicts)
21. **Never answer 422.** Valid `SESSION_START` / `RULES_UPDATE` → always 200 ACK (§1.8: "never the expected answer"; later events are graded against the correct rules either way, so 422 only loses the event's own checks). `compiler.compile()` never raises:
    - adopt the new ruleset's exact JSON (version, default, ids, priorities, enabled) every time;
    - a rule that cannot be compiled is **dropped** (never matches, its facts unknown) and logged as WARNING;
    - all rules fail → the new ruleset with zero rules + its default (not the previous ruleset).
    `CompilationFailed` stays only as an internal exception inside `app/compiler/`.
22. **Outcome parsed deterministically, not by the LLM.** Regex on the §1.7 fixed words:
    - decision: `approve it` / `hold it` / `decline it` (any inflection: "decline it", "hold it for the analysts")
    - reason: `account takeover`, `mule activity`, `social engineering scam`, `card testing`, `dormant reactivation`, `no fraud reason`
    - freeze: `freeze the account`; stop: `don't check any further rules` (true) / `keep checking the rest` (false)
    Gemini returns only the `when` condition; if its outcome disagrees with the regex, the regex wins.
23. **Cross-check every compiled condition against the text** (reject → per-rule retry → drop):
    - every number in the text appears in the condition, either as a `value` or inside a fact name (`10 minutes` → `f.out_count_10m`); no number in the condition that is not in the text;
    - every double-quoted string in the text appears as a value; every fact is `is_defined()` or a literal undefined name.
24. **Gemini quota**: one call per ruleset (enabled + uncached rules) → if the batch is invalid, one call per failed rule → model fallback `gemini-2.5-flash` → `gemini-2.5-flash-lite`; all inside the 5 s cap. Check real limits in AI Studio → Rate limits before deploying. Optional (not free): enabling billing (Tier 1) removes the quota risk for cents.
25. **Sequencer is exception-safe.** Per-event processing in `try/finally`: the event's future is always resolved and `next_seq` always advances, even if the handler throws (log the exception, answer that one event with a JSON error body). One bug must never stall the rest of the night.
26. **One test per feature keyword**, spec table copied from the PDF (traps: `card_cnt_5m`/`card_count_10m`/`card_txn_15m`/`card_30m`; `out_cnt_60m` exists but `out_count_60m` does not; `failed_25m` vs `failed_logins_{N}m`; `cash_count_60m` keyed by customer vs `cash_max_45m` by account; `dev_*` by device; include-current only for agents_90m, card_max_120m, cp_senders_30m, out_sum_30m_inc, senders_15m, senders_to_cp_60m — and only if the current event qualifies). The prompt is generated from `keywords.py` so they never drift.
27. **Facts never shrink on stop**: `facts_read(ruleset)` covers every enabled compiled rule, whether or not a stop rule fired. (Already true; keep it.)
28. **Priorities if time runs short**: early Render deploy → Night 0 replay green → deterministic modules → compiler hardening → extra nights → coverage gate (drop first).

### Still unspecified (decide, test, document in README)
- Several matching rules, no stop: final decision = most severe (DECLINE > HOLD > APPROVE); `reason_codes` = reasons of matched rules in evaluation order, deduped, `NONE` dropped when a fraud reason is present. Default used only when nothing matches.
- Duplicate comparison ignores `received_at` (spec: duplicate = "same seq, same payload"; `received_at` is network-dependent).
- Gap timer starts when the first higher seq arrives while `next_seq` is missing.

## Exact semantics to implement (from the spec)

### Request handling order
1. Body not JSON object → 400 `MALFORMED_JSON`.
2. `type` unknown → 400 `UNKNOWN_TYPE`; required field absent/`null` → `MISSING_FIELD`; wrong type / non-positive or non-int `amount` (bool is NOT int) / unknown `rail`, `entry_mode`, `verdict`, enums / bad timestamp (`YYYY-MM-DDTHH:MM:SS+06:00`) → `INVALID_FIELD`. `memo` optional/null.
3. Non-`SESSION_START` with no session → `UNKNOWN_SESSION`.
4. Money event `account_id` ∉ config.accounts, or `INTERNAL` transfer with `counterparty.account_id` ∉ accounts → `UNKNOWN_ACCOUNT`.
5. 400s: no state change, not stored, seq not consumed. Extra unknown fields ignored.

### Sequencer (per session, under `asyncio.Lock`)
- `SESSION_START` (seq 1) creates the session, compiles `config.rules` (never fails, see v4 #21), answers ACK. Stored like any response.
- seq already answered: same payload → return stored response; different payload → 409 `PAYLOAD_MISMATCH`. Payload compare = canonical JSON **excluding `received_at`** (network-dependent; Night 0 has no duplicates, so this stays an assumption).
- seq received but not yet answered (buffered or in-flight): same payload → await the same future; different → 409.
- seq < `next_seq` and was given up → 409 `STALE_SEQ`.
- seq == `next_seq` → process, then drain consecutive buffered seqs.
- seq > `next_seq` → buffer with a future; if no gap timer runs, start one for `gap_timeout_ms`. On expiry: give up every missing seq below the lowest buffered seq, advance, drain, restart timer if a new gap appears.
- Each HTTP request awaits its own future (well under 8 s: gap 1.5 s + compile).

### Pipeline (§10.2) for valid new money events
1. `SALARY_CREDIT`/`REMITTANCE_IN`: credit (even frozen), `APPROVE ["NONE"]`, no rules.
2. account frozen → `DECLINE ["ACCOUNT_FROZEN"]`, `matched_rules: []`, `actions: []`.
3. available < amount → `DECLINE ["INSUFFICIENT_FUNDS"]`.
4. rule engine: rules sorted by (priority, id code-point), enabled only; collect matches in order; stop if a matching rule has `stop`. No match → `default`.
   - Multi-match combination: see "Still unspecified" above (single source of truth).
5. decision HOLD and hour capacity used → `APPROVE`, `["HOLD_CAPACITY_EXCEEDED"]`, matched_rules unchanged. Capacity key = Dhaka date+hour of event `ts`; only final HOLDs consume.
6. final DECLINE and any matched DECLINE rule has `freeze` → `actions=[{"type":"FREEZE","account_id":…}]`, freeze account.
7. APPROVE debits; HOLD reserves; DECLINE nothing. Approved INTERNAL credits receiver immediately. `balance_after` = available balance. Store under seq.
- Non-money events → `{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}` but still appended to history.
- `ANALYST_VERDICT`: open HOLD → FRAUD releases / LEGIT captures (+ INTERNAL credit). FRAUD on a stored TRANSFER marks its payee `confirmed_fraud` regardless of decision. Otherwise no money effect.

### Facts
- `facts` = every built-in/feature keyword read by an **enabled** rule of the live ruleset, `null` if missing. No `event.*`, no undefined keywords.
- `account.balance` = available before event; `txn.hour` Dhaka hour; `txn.geo_is_home` only if event has `geo`; `txn.amount_pct_of_monthly_avg` = `amount*100 // max(1, avg)`; `counterparty.*` TRANSFER only; `first_seen_days` = Dhaka calendar-day diff; `mins_since_beneficiary_add` = floor minutes since latest BENEFICIARY_ADD by same customer with same account.
- Missing fact or wrong type → leaf false (incl. `neq`/`not_in`); `is_missing` true. `contains_any`: NFC + lower both sides, fact must be str, `""` element matches any string. Bool never equals number.

### Features (one declarative spec each)
`{event_types, key, filter, window_min, include_current, agg (count|distinct|sum|max|latest_field|mins_since), field, empty_value (0|None)}`
- History = processed, valid, non-duplicate events in seq order, any decision. Window: `t-W ≤ ts ≤ t`. Key: past event must share the key value; current event lacking key → missing.
- Implements all rows of Rule Language §2 incl. families `failed_logins_{20,30,45,60}m`, `out_count_{10,15,20,25,30}m`, `out_sum_{15,30,60,90}m`.
- Computed only when the event reaches step 4.

### Compiler (Gemini)
- One Gemini call per ruleset covering only its enabled, uncached rules; hard timeout 5 s total; cache `text → compiled` (process-wide).
- Prompt carries: condition grammar, operators, §1.7 conventions (boundaries, "either…or", "both…and", "is none of", type naming like "the number 1"), outcome words, full keyword list, the Night 0 example.
- Output validated: known ops, value types, decision/reason enums, freeze only on DECLINE, nesting ≤ 5. Unknown fact names → kept but evaluate as missing and not echoed.
- Outcome by regex (v4 #22); condition by Gemini, cross-checked (v4 #23); invalid → per-rule retry → rule dropped. Always ACK, never 422 (v4 #21).

## Tasks (TDD order — each: write failing test, implement, green)
1. **Scaffold**: requirements, app skeleton, `/health`, error handler, pytest config. *Validate*: `pytest -q`.
2. **Validation** (§8.4) — table-driven tests per error code.
3. **Session + sequencer** — tests: in-order, ooo [4,3], duplicate, mismatch, gap timeout skip, STALE_SEQ, duplicate of buffered seq.
4. **Ledger + pipeline** — tests: credit, frozen, insufficient, hold reserve, capacity overflow, freeze action, verdict release/capture, INTERNAL credit.
5. **Facts + features** — tests per feature incl. window boundaries, include_current, missing key, distinct with mixed types.
6. **Evaluator** — tests per operator, strict types, missing semantics, priority/id ordering, stop.
7. **Compiler** — unit tests with a fake LLM client; validator tests; one live smoke test (skipped without key) compiling Night 0 R-1/R-2 to the documented JSON.
8. **Replay harness** — `tools/replay.py Night_Watch_Night_0.json http://localhost:8000` must match every status/body.
9. **Extra nights** — hand-written JSON nights covering freeze, verdicts, capacity, INTERNAL, gap loss.
10. **Deploy** — `render.yaml`, push, set `GEMINI_API_KEY` in Render, replay against public URL, set UptimeRobot.
11. **Review** — `ecc:code-review`, `ecc:security-review`; fix CRITICAL/HIGH; push before 10:00 PM.

## Validation
```bash
pip install -r requirements.txt
pytest -q --cov=app --cov-report=term-missing
uvicorn app.main:app --port 8000 &
python tools/replay.py Night_Watch_Night_0.json http://localhost:8000
python tools/replay.py Night_Watch_Night_0.json https://<render-url>
```

## Risks
| Risk | Likelihood | Mitigation |
|---|---|---|
| LLM mistranslates a rule | High | regex outcome, number/quote cross-check, validator, cache; test paraphrases; temperature 0 |
| Handler exception stalls a night | Medium | try/finally in sequencer (v4 #25) |
| Gemini free-tier rate limit / latency | Medium–High | Flash model, one call per ruleset, text cache, 429 backoff inside 5 s cap |
| FastAPI default 422 on bad bodies | High if ignored | raw-body parsing on `/decide`, tested with malformed JSON |
| Multi-match decision/reason combination unspecified | Medium | severity-max + ordered reasons; adjust if Night 0/spec contradicts |
| `received_at` in duplicate comparison | Medium | exclude from payload hash |
| Render free sleeps mid-window | Medium | UptimeRobot every 5 min; state loss between nights is harmless |
| Python `bool` is `int` | High if ignored | `type(x) is int` everywhere |
| Time runs out | High | deterministic modules first (≈70 % of marks), deploy by 9:15 PM |

## Acceptance
- [ ] Night 0 replay matches 100 %
- [ ] All unit/integration tests green, coverage ≥ 80 %
- [ ] Deployed on Render, `/health` OK, UptimeRobot active
- [ ] Repo public / shared with organizers, pushed before 10:00 PM
- [ ] Participant Guidelines read; submission form filled (base URL, repo, explanation video)
