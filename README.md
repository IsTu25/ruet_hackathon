# Night Watch — Real-Time Fraud Rule Engine

**RUET CSE Fest 2K27 AI Hackathon · Mission 01**

A live HTTPS service that watches a bank's activity through the night and decides,
for every event, whether to **approve**, **hold** or **decline** it, following fraud
rules that the bank writes **in plain English** and can change at any moment.

| | |
|---|---|
| **Live service** | <https://night-watch-jcsv.onrender.com> |
| **Endpoints** | `GET /health` · `POST /decide` |
| **Stack** | Python 3.12 · FastAPI · Google Gemini (rule translation only) · Render |
| **Status** | Deployed · 369 automated tests passing · 97% coverage · practice night (Night 0) passes 7/7 live |

---

## Contents

1. [The problem in one minute](#1-the-problem-in-one-minute)
2. [Try it live](#2-try-it-live)
3. [How it works](#3-how-it-works)
4. [Turning English rules into code](#4-turning-english-rules-into-code)
5. [What we guarantee](#5-what-we-guarantee)
6. [Running on a free tier](#6-running-on-a-free-tier)
7. [Decisions on open questions](#7-decisions-on-open-questions)
8. [Testing and verification](#8-testing-and-verification)
9. [Run it yourself](#9-run-it-yourself)
10. [Project structure](#10-project-structure)
11. [What happens next](#11-what-happens-next)

---

## 1. The problem in one minute

During a "night", a bank streams events to our service: logins, SIM swaps, device
changes, new payees, transfers, card payments, cash-outs, salary credits, and analyst
verdicts on held payments. Several nights run at the same time.

For **every** event we must answer **within 8 seconds**, and the hard parts are:

- **Events arrive out of order, duplicated, or not at all.** We must still process them
  strictly in sequence order, give a repeated event the exact same answer, and skip an
  event that never arrives.
- **The fraud rules are English sentences**, for example *"If the customer failed to log in
  2 or more times in the 45 minutes before this event, and the SIM was swapped within the
  last 60 minutes, hold it as an account takeover."* The bank can replace them mid-night.
- **Money must be exact.** Balances, held amounts, frozen accounts, hourly hold limits and
  analyst verdicts (FRAUD releases a hold, LEGIT captures it) all carry through the night.

Scoring rewards applying the written rules **exactly**, not inventing extra fraud logic.

---

## 2. Try it live

**Is it up?**

```bash
curl https://night-watch-jcsv.onrender.com/health
# {"status":"ok"}
```

**A malformed event is rejected with a clear error:**

```bash
curl -X POST https://night-watch-jcsv.onrender.com/decide \
  -H 'Content-Type: application/json' -d '{"x":1}'
# HTTP 400  {"error":"MISSING_FIELD"}
```

**A real decision.** In the practice night, a customer has two failed logins and a SIM
swap 15 minutes ago, then tries to send ৳15,000 to a payee they have never paid before.
The service answers:

```json
{
  "decision": "HOLD",
  "reason_codes": ["ACCOUNT_TAKEOVER"],
  "matched_rules": ["R-ATO-03"],
  "actions": [],
  "balance_after": 65000,
  "facts": {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": true,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2
  },
  "explanation": "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2."
}
```

The ৳15,000 is reserved for an analyst, so the available balance drops from 80,000 to
65,000. Rule `R-ATO-03` arrived in a mid-night rules update, yet it still counted the
failed logins that happened **before** the update: history is never reset.

Opening the base URL or `/decide` in a browser shows `Not Found` or
`Method Not Allowed`. That is expected: only `GET /health` and `POST /decide` exist.

---

## 3. How it works

```
 POST /decide
     │
     ▼  1. Parse        raw body → JSON (bad JSON → 400 MALFORMED_JSON)
     ▼  2. Validate     every field and type checked → 400 with a precise error code
     │                  (a rejected event changes nothing)
     ▼  3. Order        per-night sequencer:
     │                    • early event   → waits for the missing ones
     │                    • duplicate     → the exact same stored answer
     │                    • changed copy  → 409 PAYLOAD_MISMATCH
     │                    • lost event    → skipped after the night's gap timeout
     │                    • late copy     → 409 STALE_SEQ
     ▼  4. Decide       the money pipeline, in the order the spec defines:
     │                    money in → credit
     │                    account frozen → DECLINE
     │                    not enough balance → DECLINE
     │                    run the rules → APPROVE / HOLD / DECLINE
     │                    hourly hold limit reached → APPROVE instead of HOLD
     │                    matched rule says freeze → freeze the account
     │                    apply: debit, reserve the hold, or settle a verdict
     ▼
 200 JSON answer: decision, reasons, matched rules, actions, facts, balance, explanation
```

**The rule engine** (step 4) has three parts:

| Part | What it does |
|---|---|
| **Facts** | Reads values about the current event, such as the amount, or whether the payee is new. |
| **Features** | Computes values from the night's history: *failed logins in the last 45 minutes*, *minutes since the SIM swap*, *distinct senders to this payee in 30 minutes*, and every other keyword in the official keyword table, each with its own window, key and counting rule. |
| **Evaluator** | Checks enabled rules in priority order, honours "don't check any further rules", and combines the matches into one decision. |

**AI is used in exactly one place:** translating each English rule into a JSON condition,
once, when the rules arrive. Every transaction is decided by ordinary, tested Python in
about 0.3 seconds, with no AI call.

---

## 4. Turning English rules into code

A rule has two parts, and we handle them differently:

```
"If the customer failed to log in 2 or more times in the 45 minutes before this event,
 and the SIM was swapped within the last 60 minutes,"          ← condition → Gemini
"hold it as an account takeover, and keep checking the rest."  ← outcome   → exact parsing
```

- **The outcome** uses fixed wording ("hold it", "decline it", "as card testing", "freeze
  the account", "don't check any further rules"), so it is parsed exactly, without AI.
- **The condition** is translated by Gemini into a JSON tree, such as
  `{"all": [{"fact": "f.failed_logins_45m", "op": ">=", "value": 2}, …]}`.
- **Every translation is checked before use:**
  - only keywords from the official keyword table and the allowed operators
  - every number and every quoted word in the sentence must appear in the result,
    and nothing extra may appear
  - a failed check is retried once; a rule that still fails is dropped, never guessed
- **Translations are cached by rule text**, so the same rule is never translated twice,
  and the practice night's rules are pre-compiled.
- **A rules update is always acknowledged.** The spec states that the expected answer to a
  rules update is always an acknowledgement, so we keep every rule that compiled and the
  new default, instead of rejecting the whole update.

---

## 5. What we guarantee

| Area | Guarantee |
|---|---|
| **Validation** | Every malformed event gets the exact error code from the spec, and changes nothing. |
| **Ordering** | Events are processed strictly by sequence number, never by arrival time. |
| **Idempotency** | A repeated event always gets the identical answer, even if only `received_at` differs. |
| **Concurrency** | Many nights run at once with no shared state; a burst of 30 parallel requests is tested. |
| **Isolation** | Two nights with the same account IDs never affect each other. |
| **Money** | Balances, holds, freezes, hourly hold limits and analyst verdicts are exact; a hold's hourly slot is never refunded. |
| **Facts** | Each answer lists exactly the keywords read by the enabled rules; a missing value is `null`, never guessed. |
| **Fault tolerance** | A crash on one event can never stall the rest of its night; a slow translation is capped at 5 s, so the 8 s limit holds. |
| **Resource limits** | Bodies over 1 MB are rejected, and nights idle for 6 hours are removed from memory. |

---

## 6. Running on a free tier

Everything runs on free plans, so we designed around their limits:

- **Hosting:** Render's free web service, one process holding all nights in memory. An
  uptime monitor pings `/health` every 5 minutes so the service never goes to sleep.
- **Gemini quota:** we call Gemini only when rules arrive, never per transaction. In
  addition:
  - one request per ruleset, with translations cached by rule text
  - at most 3 Gemini calls at a time across all nights
  - no repeated calls after a rate-limit error
- **Gemini speed:** if one model is slow or busy, the same request goes to a second model
  (`gemini-3.5-flash`, then `gemini-flash-lite-latest`), and several API keys can take over
  from each other. A model that returns a rate-limit error is skipped for 60 seconds.
- **Secrets:** API keys live only in the hosting dashboard and a local `.env` file, which
  git ignores. No key is in the repository or its history.

---

## 7. Decisions on open questions

| Question | Our answer |
|---|---|
| Several rules match | **The strictest decision wins** (DECLINE > HOLD > APPROVE). *Confirmed by the organizers.* |
| Which reason codes are returned | **Only from matched rules whose decision is the winning one**, in evaluation order; `matched_rules` lists every matched rule. *Confirmed by the organizers.* |
| What counts as a duplicate | **Same night, same sequence number, same payload; `received_at` may differ.** *Confirmed by the organizers.* |
| A rule that cannot be translated | Dropped for that ruleset, never guessed. The update is still acknowledged. |
| A keyword outside the official table | Treated as missing (`null`), never rounded to a similar keyword. |
| A stop rule fires | Later rules are not checked, but their keywords still appear in `facts`, since the spec lists facts for every enabled rule. |

---

## 8. Testing and verification

| Check | Result |
|---|---|
| Automated tests (`make test`) | **369 passed**; 2 live-Gemini tests are skipped unless `RUN_LIVE_GEMINI=1` |
| Code coverage | **97%** |
| Practice night, replayed with events out of order (`make replay`) | **7 / 7** correct |
| Practice night against the live service | **7 / 7** correct, about 0.3 s per decision |
| Type checking (mypy) | Clean |
| Security scan (bandit) and dependency audit (pip-audit) | No real findings |
| Code reviews | Independent automated reviews for correctness, Python quality and security; all findings fixed |

Every change was built test-first: a failing test was written and committed before the
code that fixed it.

`tools/replay.py` plays a recorded night against any URL the way the grader does,
including out-of-order bursts, and compares every graded field of every answer.

---

## 9. Run it yourself

Requirements: Python 3.12 and a Gemini API key.

```bash
git clone https://github.com/IsTu25/ruet_hackathon.git
cd ruet_hackathon
make setup                                   # virtual environment + pinned dependencies
echo "GEMINI_API_KEY=your-key-here" > .env   # your key; .env is git-ignored, never commit it
make test                                    # test suite with coverage
make run                                     # service at http://localhost:8000
```

In a second terminal:

```bash
make replay                                              # practice night against localhost
URL=https://night-watch-jcsv.onrender.com make replay    # or against the live service
curl http://localhost:8000/health
```

| Setting (in `.env`) | Meaning |
|---|---|
| `GEMINI_API_KEY` | Gemini key used to translate rules |
| `GEMINI_API_KEYS` | Optional: several comma-separated keys that take over from each other |
| `GEMINI_MODEL` | Optional: first model to try (default `gemini-3.5-flash`) |

---

## 10. Project structure

```
app/
├── main.py            FastAPI app: GET /health, POST /decide
├── service.py         reads the raw request, size limits, routes to a night
├── validation.py      every field and type check, with the spec's error codes
├── session.py         one isolated state per night; idle nights are removed
├── sequencer.py       ordering, duplicates, lost and late events
├── pipeline.py        the money pipeline and the response
├── ledger.py          balances, holds, freezes, hourly hold limits, verdicts
├── facts.py           values about the current event
├── features.py        values computed from the night's history
├── evaluator.py       runs the rules and combines matches into one decision
├── models.py · constants.py · errors.py · timeutil.py   shared types, enums, Dhaka time
└── compiler/
    ├── compiler.py    English ruleset → compiled rules (cache, retries, time limit)
    ├── gemini.py      Gemini client: model fallback, key pool, cooldowns
    ├── outcome.py     exact parsing of a rule's outcome
    ├── prompt.py      translation instructions built from the keyword table
    ├── keywords.py    the official keyword table
    ├── validate.py    checks every translation against the table and the sentence
    └── seed.py        pre-compiled practice-night rules
tests/                 369 tests: unit, pipeline, API, concurrency and load
tools/replay.py        replays a recorded night and compares every answer
docs/DEMO.md           a longer walkthrough with examples
render.yaml            deployment configuration (one worker, health check)
```

---

## 11. What happens next

**During the evaluation window (until 12 December 2026, 10 PM):**

- The service stays live and unchanged on Render, with no redeploys, because a redeploy
  would reset the nights held in memory.
- An uptime monitor keeps it awake and alerts us if `/health` stops answering.
- The grader replays hidden nights with new accounts, rules and thresholds; no work is
  needed from us.

**After the evaluation:**

- Revoke and replace every Gemini API key used during the contest.
- Improvements we would make with more time:
  - more hand-written test nights covering every rule wording in the language guide
  - a deterministic parser for the most common rule phrasings, so fewer rules depend
    on Gemini's speed
  - a paid Gemini tier, or a second AI provider as a backup, to remove the free-tier
    rate-limit risk
  - saving night state outside memory, so a restart no longer loses running nights
