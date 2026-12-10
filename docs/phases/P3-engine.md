# P3 — Deterministic engine: ledger, pipeline, facts, features, evaluator (Track B, 45 min) — Facts 18 + Rule engine 14 + Ledger 10 + Consequences 12

Read REQUIREMENTS R4–R9 first. Everything here is pure Python over `SessionState`; no I/O, no AI. Can be built in parallel with P1/P2 against the interfaces in PLAN §2; tests construct `SessionState` directly and feed hand-written compiled rulesets (from P4's Night 0 example), so no compiler is needed.

## Build order (commit after each sub-step if time is tight)
### 3a. `engine/timeutil.py`
- `parse_ts(s) -> datetime` (aware, +06:00). `dhaka_hour(ts)=int(ts[11:13])`, `hour_key(ts)=ts[:13]`, `mins_between(t_prev, t_now)=int((t_now-t_prev).total_seconds()//60)`, `day_diff(first_seen, ts)=(date.fromisoformat(ts[:10]) - date.fromisoformat(first_seen)).days`.

### 3b. `engine/evaluator.py` (pure)
- `MISSING = object()`. `is_num(x) = type(x) is int` (floats never appear in rules; bool excluded by `type`).
- `leaf(fact_val, op, value)`:
  - `is_missing`: `fact_val is MISSING or fact_val is None`.
  - if fact missing/None → False (all other ops).
  - eq/neq: `type(fact_val) is type(value)` required else False; then ==/!=.
  - gt/gte/lt/lte: both `is_num` else False.
  - in/not_in: value must be list else False; `match = any(type(e) is type(fact_val) and e == fact_val for e in value)`; in → match; not_in → not match.
  - contains_any: fact must be str, value list; `f = nfc(fact).lower()`; any(`isinstance(e,str) and nfc(e).lower() in f`); empty → False.
  - unknown op → False.
- `cond(node, lookup)`: `all` (empty True), `any` (empty False), `not`, leaf. Depth guard 10.
- `evaluate(ruleset, lookup) -> list[rule]`: iterate rules sorted by `(priority, id)`, skip disabled, if match → append; if stop → break.
- `facts_read(ruleset) -> list[str]`: walk `when` of **all enabled rules**, collect fact names not starting with `event.` and present in the registry (built-ins + features); stable order.

### 3c. `engine/policy.py` — ASSUMPTION A1 in ONE function
```python
SEVERITY = {"APPROVE":0, "HOLD":1, "DECLINE":2}
def combine(matched, default) -> (decision, reason_codes):
    if not matched: return default["decision"], [default["reason"]]
    decision = max(matched, key=lambda r: SEVERITY[r["then"]["decision"]])["then"]["decision"]
    reasons = dedupe([r["then"]["reason"] for r in matched])           # evaluation order
    if len(reasons) > 1: reasons = [x for x in reasons if x != "NONE"]
    return decision, reasons
```
Keep alternative modes behind a constant (`REASON_MODE = "all_matched" | "final_decision_only" | "first_match"`) so P5 can flip it in one line after Night 0 replay.

### 3d. `engine/features.py` — table-driven (REQUIREMENTS R9 table is the spec)
```python
@dataclass(frozen=True)
class FeatureSpec: agg: str  # count|sum|max|distinct|last_field|mins_since
    types: frozenset; key: str; window: int|None; inc: bool; filt: Callable|None=None; field: str|None=None
FEATURES: dict[str, FeatureSpec] = {...}   # every concrete name, expand {N} families explicitly
```
- `key` extractors: `account_id`, `customer.id`, `card_id`, `device_id`, `counterparty.account_id` via `get_path(event, path)`; None → missing.
- `compute(name, history, event) -> value|MISSING`: current key missing → MISSING. Candidates = history events with type in types, key equal (`type(a) is type(b) and a == b`), ts in `[t−W, t]` (W in minutes; None = unbounded), filter true; plus current event if `inc` and qualifies.
  - count → len; sum → sum of int `amount` (skip if absent); max → max or MISSING; distinct → `len({(type(v).__name__, v) for v in field values if present})`; last_field → latest candidate's field (MISSING if that event lacks it or it is None); mins_since → `mins_between(latest.ts, event.ts)` or MISSING.
- Performance: nights are small; a linear scan of history is fine (< 1 ms for a few hundred events). Optional per-key index if history > 2 000.
- Compute lazily: only names in `facts_read(ruleset)` + any fact a rule's condition touches (same set). Memoise per event.

### 3e. `engine/facts.py`
- `builtin(name, state, event, pre_balance)` per REQUIREMENTS R8 (money-out only; TRANSFER-only ones missing otherwise; geo_is_home only TRANSFER/MFS_CASHOUT).
- `event.<path>` lookup: walk dict; absent or None → MISSING (⚠ `event.memo` null → missing; "" present).
- `lookup(name)`: `event.` → path; registry built-in → builtin; `f.` in FEATURES → compute; else MISSING.
- `facts_output(names) -> {name: value or None}` for `facts_read` names only.

### 3f. `engine/ledger.py`
- `available(acct)`; `debit`, `reserve(seq)`, `credit`, `release(seq)`, `capture(seq)`. Keep a single `balance` = available (credits/debits/reserves adjust it; release adds back; capture changes nothing on available but closes hold). Store holds in `state.holds`.

### 3g. `engine/pipeline.py` — `process(state, event) -> (status, body)`
- Non-money types: append to history, plus side effects: ANALYST_VERDICT (R4: open HOLD → FRAUD release / LEGIT capture + INTERNAL credit; FRAUD on a stored TRANSFER (any decision) → `confirmed_fraud.add(cp)`); then plain ACK. ⚠ ANALYST_VERDICT with `ref_seq ≥ its own seq` or ref not in `events_by_seq` → no effect.
- SESSION_START / RULES_UPDATE handled by sequencer+compiler (P4) — pipeline just installs the result and ACKs.
- Money: steps 1–7 exactly (REQUIREMENTS R5). `pre_balance` captured before step 4 = `account.balance` fact. HOLD capacity: `if decision=="HOLD": if hold_used[k] >= hold_cap: decision="APPROVE"; reasons=["HOLD_CAPACITY_EXCEEDED"] else hold_used[k]+=1`. Freeze: final DECLINE and any matched rule with decision DECLINE and freeze → action + `frozen=True`. Apply: APPROVE debit (+INTERNAL receiver credit), HOLD reserve (record Hold with internal_to), DECLINE nothing. `balance_after = acct.balance`.
- Response body: `{"decision","reason_codes","matched_rules":[ids],"actions","balance_after","facts","explanation"}`. Steps 1–3: `facts: {}`.
- Append event to `history` and `events_by_seq` for **every** processed valid event (all types, all decisions).

### 3h. `engine/explain.py`
Copy the Night 0 format exactly: `f"{decision} by {', '.join(ids)} ({', '.join(reasons)}); facts: {k=v, ...}."` with JSON-style values (`true/false/null`), e.g. `"HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, counterparty.is_new=true, f.out_count_10m=0, f.failed_logins_45m=2."`. For system codes / no match use e.g. `"DECLINE by pipeline (INSUFFICIENT_FUNDS)."` / `"APPROVE by default (NONE); facts: ...."`. Not scored; must be a string and never raise.

## Acceptance tests
`tests/test_evaluator.py`
- Strict types: `{"fact":"counterparty.is_new","op":"eq","value":1}` with fact True → False. `in [1]` with fact True → False. gte with bool fact → False.
- Missing fact: neq → False, not_in → False, `not(neq)` → True, is_missing → True; None same as missing.
- contains_any: "Invest BONUS" vs ["bonus"] → True; NFC: decomposed "é" matches composed; [""] matches any present string; [] → False; non-string fact → False.
- all [] True, any [] False. Priority/id tie ordering ("R-10" < "R-2" by code point). Stop halts; non-matching stop rule does nothing; disabled skipped.
- facts_read includes facts of rules after a stop rule and excludes event.* and disabled rules.
`tests/test_features.py` (hand-built histories with explicit ts)
- Window boundary: event exactly W minutes earlier counts; W min + 1 s earlier does not.
- INC features count current event (f.out_sum_30m_inc, f.senders_15m) and others don't.
- distinct: values of different types differ.
- last_memo when latest transfer has memo null → missing (does not fall back).
- f.dev_big_60m on MFS_CASHOUT → missing (no device_id). f.failed_logins_45m sees LOGINs from before a RULES_UPDATE.
- mins_since floors (59 min 59 s → 59).
`tests/test_ledger_pipeline.py`
- Money-in credited into frozen account; APPROVE.
- Funds check uses available (after holds); balance_after on each decision.
- HOLD capacity per Dhaka date+hour; capacity-exceeded keeps matched_rules; next hour resets; resolving a hold does not free capacity.
- Freeze only when final DECLINE and a matched DECLINE rule has freeze; later money-out → ACCOUNT_FROZEN.
- INTERNAL approved → receiver credited; INTERNAL held + LEGIT → receiver credited; + FRAUD → sender released, receiver not.
- Verdict on non-HOLD / resolved / unknown / future seq → no effect. FRAUD on declined TRANSFER → later transfer to same payee has confirmed_fraud true.
- **Night 0 exact (golden test):** feed seqs 1–7 of `tests/fixtures/Night_Watch_Night_0.json` straight into `pipeline.process` with the R-1/R-2 compiled rules from RL §1.7 → seq 6 body must equal the fixture body (HOLD, ["ACCOUNT_TAKEOVER"], ["R-ATO-03"], balance_after 65000, the 4 facts, explanation string).
- Night 0 R-2 rules (compiled form from RL §1.7) on a SIM_SWAP + new-payee transfer → DECLINE ACCOUNT_TAKEOVER, FREEZE action, facts contain f.mins_since_sim_swap, counterparty.is_new, f.out_count_10m, f.failed_logins_45m (R-ATO-03's facts too, even though R-ATO-02 stopped).

## Commit gate
All tests green · `ruff` clean · commit `phase-3: deterministic engine` · merge into main after Track A's P2 (pipeline plugs into `process_at_turn`) · deploy.
