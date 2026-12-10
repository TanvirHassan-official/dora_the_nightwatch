# Night Watch — Master Build Plan (2-hour preliminary)

Read order for any coding agent: **PLAN.md → REQUIREMENTS.md → your phase file in `phases/`**.
The organiser PDFs are authoritative. REQUIREMENTS.md is a verified digest of them; where this plan says "ASSUMPTION", verify against `Night_Watch_Night_0.json` as soon as it is available.

---

## 0. Verdict on the draft plans

| Draft | Verdict | Use it? |
|---|---|---|
| `01-full-post-decide-flow.md` | Mostly accurate, good module map. **Gaps:** no gap-timeout algorithm (when the timer starts, what gets given up), no rule for duplicates of *buffered* (not yet processed) events, no decision/reason combination rule for multiple matched rules, misses the Python `bool`-is-`int` trap, misses the "facts include rules after a stop rule" subtlety, hold capacity keyed only by "hour" (must be date+hour), no compile-before-turn latency strategy, no hosting sleep risk. | Use as background only. This plan supersedes it. |
| `02-ai-rule-compiler.md` | Accurate digest of Rule Language §1. **Gaps/errors:** treats unknown facts as possibly a validation failure (WRONG: the spec deliberately sends unknown facts; they must compile to an always-missing leaf, never to 422); "return failure on ambiguity" leads to 422 which is *never* the correct answer; no latency budget, no parallelism, no cache, no fallback to the previous rule with the same id. | Use §4–§6 as prompt material. Compiler design here supersedes the rest. |

Neither draft is garbage; neither is complete enough to build from.

---

## 1. Stack decision

**Recommendation: Python 3.12 + FastAPI + Uvicorn (1 worker, 1 instance), in-memory state, asyncio.** Keep it.

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **Python + FastAPI** | Fastest to write; unbounded ints (spec: numbers "may exceed 32 bits"); asyncio fits "hold the request until its seq turn"; best LLM SDKs | `bool` is a subclass of `int` (`True == 1`, `1 in [True]`, `{1, True}` has 1 element) — must be neutralised in evaluator/validator/distinct-count; GIL irrelevant at 30-req bursts | **Use** |
| Node/TS (Fastify) | Good async | `JSON.parse` loses precision above 2^53 — direct conflict with ">32-bit numbers"; needs a bigint JSON parser | No |
| Go | Great concurrency, strict types | Slower to write in 85 min; LLM glue more verbose | No (time) |

Rules that follow from the stack:
- **Do NOT let FastAPI parse/validate the body** (its default 422 shape breaks the error contract). Read `await request.body()`, parse with `json.loads` yourself, validate with a table-driven validator (`app/validation/`). Pydantic is optional for internal models only, never for request validation.
- **Exactly one process, one worker, one instance.** State is in memory and per-session ordering needs one owner. No autoscaling, no `--workers N`, no gunicorn multi-worker.
- Disable `/docs`, `/redoc`, `/openapi.json`.

### AI provider for the rule compiler
- **Anthropic Claude, model `claude-opus-5-5` with `output_config.effort="low"`** (thinking can't be turned off on Opus 5.5; low effort is the speed lever). If measured p95 per rule exceeds ~3 s, switch the single `COMPILER_MODEL` env var to `claude-sonnet-5-5` or `claude-haiku-5-5` (your call — accuracy vs latency). Any provider works; the compiler module hides it behind one function.
- Official `anthropic` Python SDK, `AsyncAnthropic`, `timeout=5.0`, `max_retries=0` (we control retries against the 8 s budget).
- **Compile each rule in parallel** (`asyncio.gather`), not the whole ruleset in one call.
- **Cache** compiled AST by `sha256(rule_text + COMPILER_VERSION)` process-wide (hidden nights probably reuse texts across sessions → most compiles become cache hits).
- **Pre-compile on arrival**, not on turn: when a SESSION_START/RULES_UPDATE request arrives (even if buffered out of order), start its compile task immediately; at its turn, await the task.
- **Fallbacks, in order:** (1) cache hit; (2) LLM → validate → one retry with the validator error if time remains (deadline 6.0 s from request arrival); (3) if a rule still fails, reuse the *previous ruleset's compiled rule with the same id* (Night 0 shows rules are re-worded on update); (4) otherwise drop that rule (treat as never-matching, contributes no facts). **Return ACK whenever the ruleset JSON is valid**; return 422 only if the provider is totally unreachable *and* there is nothing to fall back to — 422 is never the expected answer (Rule Language §1.8).
- Optional stretch: a tiny deterministic regex pre-parser for the outcome clause (decision/reason/freeze/stop words are fixed vocabulary, §1.7) to cross-check the LLM's `then`/`stop`.

### Hosting
Hard constraints: public HTTPS, **single always-on instance, never sleeps, never auto-scales**, up for 48 h after 10 PM.
- **Recommended: Render (Docker web service) on a paid Starter instance** or **Railway** — both deploy from GitHub in ~5 min. Set instance count = 1.
- If you must use a free tier that sleeps (Render free sleeps after ~15 min idle): a sleeping service makes the **next night's SESSION_START hit a cold start > 8 s → timeout → the whole night fails** (every later event gets UNKNOWN_SESSION). Mitigate with an external pinger (UptimeRobot / cron-job.org hitting `/health` every 5 min). Restarts also wipe in-memory nights — acceptable risk, but avoid any platform that restarts frequently.
- Google Cloud Run only with `min-instances=1, max-instances=1`, CPU always allocated.
- Secrets: `ANTHROPIC_API_KEY` as a platform env var only. Never in the repo, never logged.

---

## 2. Architecture (module boundaries = phase boundaries)

```
app/
  main.py                 FastAPI app, routes, body-size limit, exception → error-body mapping
  config.py               env settings (model, timeouts, limits) — no secrets in code
  domain/constants.py     event types, money-in/out sets, enums, error codes, reason codes
  domain/errors.py        ApiError(status, code)
  validation/schemas.py   per-type required-field table (declarative)
  validation/validator.py validate(body) -> Event | raises ApiError(400, ...)
  session/state.py        SessionState, Account, Hold, StoredResponse dataclasses
  session/store.py        SessionStore: create/get, TTL eviction, max-sessions cap
  session/sequencer.py    per-session ordering, buffering, gap timeout, dup/mismatch/stale
  engine/ledger.py        available balance, debit/reserve/credit/capture/release
  engine/timeutil.py      parse ts, dhaka hour, minutes-between, day diff
  engine/features.py      every f.* feature (pure functions over history)
  engine/facts.py         built-in facts + event.* resolution + facts-output builder
  engine/evaluator.py     condition evaluation (strict types), rule ordering, stop
  engine/policy.py        combine matched rules -> decision/reason_codes (ONE place to tune)
  engine/pipeline.py      steps 1–7 of §10.2, verdicts, non-money events
  engine/explain.py       explanation string
  compiler/registry.py    machine-readable keyword table (from REQUIREMENTS.md §K)
  compiler/prompt.py      system prompt + few-shot (Night 0 example)
  compiler/llm.py         provider call (only file that knows the SDK)
  compiler/ast_validator.py  structural validation of LLM output
  compiler/service.py     cache, parallel compile, deadline, fallbacks
tests/
  test_validation.py  test_sequencer.py  test_ledger_pipeline.py
  test_evaluator.py   test_features.py   test_compiler_offline.py
  test_night0_replay.py  (replays Night_Watch_Night_0.json against the app)
```

Core principle: **AI translates once per ruleset; Python validates and executes everything deterministically.** The LLM never sees event data (memos never reach it).

Request flow: `body bytes → size check → json parse → validate (400s) → session lookup (UNKNOWN_SESSION) → account checks (UNKNOWN_ACCOUNT) → sequencer.submit(event) [dup/mismatch/stale/buffer/wait] → at turn: pipeline.process(state, event) → store response → resolve waiter futures → HTTP`.

### Interface contracts (fixed now so tracks can work in parallel)
```python
# validation
def validate(body: Any) -> dict            # returns the event dict, or raises ApiError(400, CODE)
# sequencer
async def submit(state: SessionState, event: dict, fingerprint: str) -> tuple[int, dict]   # (status, body)
# pipeline (sync, pure w.r.t. state passed in; called only under the session lock, at the event's turn)
def process(state: SessionState, event: dict) -> tuple[int, dict]
# compiler
async def compile_ruleset(ruleset: dict, previous: CompiledRuleset | None, deadline: float) -> CompiledRuleset | None  # None => 422
# CompiledRuleset = {"version", "default": {"decision","reason"}, "rules": [ {"id","priority","enabled","when","then":{"decision","reason","freeze"},"stop"} ]} sorted by (priority, id)
# evaluator
def evaluate(ruleset, fact_lookup: Callable[[str], Any]) -> list[dict]   # matched rules in eval order (honours stop)
def facts_read(ruleset) -> list[str]     # fact keywords read by ENABLED rules (all of them, ignoring stop)
```
Missing fact sentinel: use a module-level `MISSING = object()`; `None` in JSON output.

---

## 3. Phases, tracks and time budget

Now ≈ 8:35 PM. Lock is **10:00 PM**. Code is not the differentiator but time is — so run **parallel tracks with disjoint files**, each with its own commit gate. If you only have one agent, do phases in numeric order and apply the cut-line.

| Time (BST) | Track A (service core) | Track B (engine) | Track C (compiler) |
|---|---|---|---|
| 8:35–8:50 | **P0** scaffold, /health, stub /decide, Dockerfile, **deploy live** | P3 timeutil + evaluator + policy | P4 registry + prompt + llm.py |
| 8:50–9:10 | **P1** validation & error contract | P3 features + facts | P4 ast_validator + service (cache, parallel, fallback) |
| 9:10–9:30 | **P2** sessions, sequencer, idempotency | P3 ledger + pipeline + verdicts | P4 offline tests + latency check |
| 9:30–9:45 | **P5** integrate B+C, Night 0 replay, fix diffs | (joins P5) | (joins P5) |
| 9:45–9:52 | **P6** security pass, final deploy, smoke test on live URL | | |
| 9:52–9:58 | **Submit form** (URL, repo access to organiser, video ≤ 2 min) | | |

**Cut-line rules (apply without debate):**
- 9:15: if P2 sequencer is not passing, ship strict in-order processing with gap timeout only (still score validation/ledger).
- 9:40: if the compiler is not integrated, ship with "rules = default only" and **ACK** every SESSION_START/RULES_UPDATE (never 422).
- 9:50: code freeze. Only redeploys of already-committed code.
- Every phase ends with a deploy of `main` once P0 exists (deploy is cheap; a broken deploy at 9:58 is fatal).

Per-phase commit gate (every phase file repeats its own concrete gate):
1. `pytest -q` green for that phase's tests + all earlier tests.
2. `ruff check` (if installed) clean; no secrets in diff (`git diff | grep -i "sk-ant\|api_key="` empty).
3. `curl` smoke test from the phase file passes locally.
4. Commit `phase-N: <title>`, push, confirm deploy health.

---

## 4. Scoring → priorities

| Dimension | Marks | What earns it | Phase |
|---|---|---|---|
| Facts & features | 18 | exact `facts` values for every fact read by enabled rules | P3 (+P4 for which facts) |
| Rule engine | 14 | decision / reason_codes / matched_rules | P3 + P4 |
| Concurrency | 12 | rush of ~30 same-account debits → no overdraft, right balances | P2 + P3 |
| Out-of-order | 12 | buffering, gap timeout, STALE_SEQ | P2 |
| Consequences (Taka) | 12 | applying the rules **exactly** (not "smarter") | P3 + P4 |
| Ledger | 10 | balance_after, holds, verdicts, INTERNAL credit | P3 |
| Idempotency | 9 | exact replay, PAYLOAD_MISMATCH | P2 |
| Validation | 7 | 400 codes | P1 |
| Isolation | 6 | sessions never share state | P2 |

≈ 56 marks (concurrency, OOO, ledger, idempotency, validation, isolation) are fully deterministic and LLM-independent → Track A/B correctness first. Facts & rule engine (32) need the compiler. Grading is "against your own night", so one wrong answer does not cascade — robustness (never crash, always answer < 8 s with valid JSON) beats perfection.

---

## 5. Security posture (primary concern)

1. **Prompt injection in rule text:** rule text goes to the LLM only as delimited data inside a fixed system prompt; the LLM has no tools; output is JSON parsed and validated against a closed grammar (ops, decisions, reasons, depth ≤ 5, value types). The LLM output is never `eval`'d / executed. A hijacked output can at worst produce a valid-but-wrong rule — and only for that rule.
2. **Memo / free text is data, never instructions:** memos never go to the LLM; `contains_any` is plain substring on NFC+lower.
3. **Input limits:** max body 256 KB (rulesets can be a few KB; generous), JSON parse rejects `NaN/Infinity` (`parse_constant` raises → MALFORMED_JSON), nesting depth guard, max sessions in memory (e.g. 5 000) with TTL eviction (30 min after SESSION_END, 3 h idle), per-session buffer cap (e.g. 2 000 pending seqs), seq must be ≥ 1 integer (not bool).
4. **Resource/time limits:** every request has a hard internal deadline (7.0 s) after which it returns its best available answer path (never hang); LLM timeout 5 s; no unbounded loops over history (history per night is small; still use per-key indexes).
5. **Secrets:** env vars only; `.env` in `.gitignore`; never log headers/keys; log only session_id, seq, type, status, latency.
6. **Errors:** never echo input or stack traces; all unexpected exceptions → still a valid response path (for money events: safest is the deterministic pipeline result; if the pipeline itself crashes, return 200 with default decision rather than 500 — 500 fails all checks anyway, and a crash must not poison the session: catch per-event, store, advance).
7. **Supply chain:** pin versions in `requirements.txt`; non-root user in Dockerfile; slim base image.
8. **No extra surface:** only `/health` and `/decide`; no CORS; docs disabled.

---

## 6. Night 0 findings and remaining assumptions

`fixtures/Night_Watch_Night_0.json` (night P-03, 7 deliveries) was checked against this plan:

**Confirmed by Night 0**
- seq 6 TRANSFER 15000 from 80000 → `HOLD`, `["ACCOUNT_TAKEOVER"]`, `["R-ATO-03"]`, `balance_after 65000` (HOLD reserves), `actions []`.
- `facts` = every built-in fact and feature read by **all enabled rules**, including R-ATO-02 which did not match: `{"f.mins_since_sim_swap":15, "counterparty.is_new":true, "f.out_count_10m":0, "f.failed_logins_45m":2}`. No `event.amount` (event.* is excluded). Order = first appearance walking rules in evaluation order, then the condition tree depth-first (graded per value, but keep this order anyway).
- `f.failed_logins_45m = 2` counts LOGINs at seq 2 and 3, which were processed **before** the RULES_UPDATE that introduced the feature.
- The ooo wave sends seq 4 then 3 concurrently (`waves:[{"kind":"ooo","order":[4,3]}]`, deliveries carry `"wave":"ooo","block":0`). Both expect plain ACK. Seq 4 must be held until 3 arrives (< 100 ms later), with no gap timeout firing.
- Explanation format the organisers use (not scored, but copy it): `"HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2."`. Booleans are lower case, null is `null`.
- `saved_reference: -22500` = −1.5 × 15000, so the official rules hold an honest customer here and that still scores 1. **Never add your own fraud logic.**
- The event has `received_at` 3 s after `ts`. Nothing uses it.

**Still unverified (Night 0 has a single matched rule, no duplicates, no errors, no lost events)**
| # | Assumption | Where |
|---|---|---|
| A1 | Multiple matched rules: decision = most severe (DECLINE > HOLD > APPROVE); reason_codes = reasons of all matched rules in evaluation order, de-duplicated, NONE dropped if another reason exists; no match → default decision, `[default.reason]` | engine/policy.py (`REASON_MODE` switch) |
| A2 | Payload fingerprint = canonical JSON of the whole body (sorted keys) **excluding `received_at`** | sequencer |
| A3 | Gap timer for a hole starts when the first event after the hole arrives; deadline = that arrival + gap_timeout_ms; on expiry every missing seq below the lowest buffered seq is given up | sequencer |
| A4 | A duplicate of a buffered (not yet processed) seq waits and gets the same response; a different payload → 409 PAYLOAD_MISMATCH immediately | sequencer |
| A5 | balance_after on DECLINE = current available balance (unchanged) | pipeline |
| A6 | Customer-block enum fields (segment, age_band) are validated → INVALID_FIELD on unknown value | validator |

Copy `fixtures/Night_Watch_Night_0.json` into the repo at `tests/fixtures/` in P0. P3 and P5 tests replay it.
