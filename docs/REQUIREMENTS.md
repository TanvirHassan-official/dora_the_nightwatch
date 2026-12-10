# Night Watch — Verified Requirements Digest

Source: Problem Statement (PS) and Rule Language (RL) PDFs. Section refs in brackets. ⚠ = subtle, easy to get wrong.

## R1. HTTP contract [PS §5, §8]
- `GET /health` → 200 `{"status":"ok"}`. Grader waits ≤ 90 s before the first night only.
- `POST /decide` for every event type. Response JSON within **8 s** or every check fails and ⚠ the event has **no money effect** (so a timed-out event must not mutate state — keep processing well under 8 s).
- 200 body: `decision, reason_codes, matched_rules, actions, balance_after (money only, else omit/null), facts, explanation (every money event, string)`.
- Non-money events (incl. SESSION_START/END, RULES_UPDATE success, ANALYST_VERDICT, LOGIN…): exactly `{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}`.
- Errors: `{"error":"CODE"}` with status. 422 only on SESSION_START / RULES_UPDATE. Any other status or non-JSON → all checks fail.
- Enum strings exact upper case. Unknown extra request fields: ignore. Unknown response fields: ignored by grader.

## R2. Validation errors [PS §8.4, §7]
| Status | Code | When |
|---|---|---|
| 400 | MALFORMED_JSON | not valid JSON, or not a JSON **object** (array, string, number…) |
| 400 | MISSING_FIELD | required field absent **or null** ⚠ except `memo` (absent/null OK) and `counterparty.first_seen` (key required, value may be null) |
| 400 | INVALID_FIELD | wrong type / impossible value: non-integer or ≤0 amount (⚠ `true` is not an int; `10.0` is not an int), unknown rail/entry_mode/verdict/segment/age_band, malformed timestamp (must match `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$` and be a real date), seq not a positive int, success not bool, ref_seq not int… |
| 400 | UNKNOWN_TYPE | `type` not one of the 15 types |
| 400 | UNKNOWN_SESSION | no SESSION_START seen for session_id (any non-SESSION_START type) |
| 400 | UNKNOWN_ACCOUNT | money event `account_id` not in config.accounts, or INTERNAL transfer `counterparty.account_id` not in config.accounts |
| 409 | PAYLOAD_MISMATCH | seq already known with a different payload |
| 409 | STALE_SEQ | seq already given up (night moved past it) |
| 422 | COMPILATION_FAILED | could not compile a valid ruleset (never the expected answer) |

- ⚠ Each invalid test event has exactly one problem. A 400 changes no state, is not stored, does **not** take the seq's turn (a valid event with that seq may come later). A 422 **does** take the turn and is replayed for duplicates.
- Suggested check order: JSON → object → `type` present/known → envelope fields → type-specific fields (presence then type/value) → session exists → accounts exist → sequencer (dup/mismatch/stale).
- Missing `type` field → MISSING_FIELD; present but unknown → UNKNOWN_TYPE.
- Required fields per type [PS §7.3]: envelope `session_id(str), seq(int≥1), type(str), ts(ts), received_at(ts)` on all. Then:
  - ANALYST_VERDICT: ref_seq(int), verdict(FRAUD|LEGIT)
  - BENEFICIARY_ADD: customer, beneficiary{account_id,bank,name}
  - BILL_PAY: customer, account_id, amount, biller_category(str)
  - CARD_TXN: customer, account_id, amount, card_id, merchant{id,category,country}, entry_mode(ONLINE|POS)
  - DEVICE_CHANGE: customer, old_device_id, new_device_id
  - LOGIN: customer, device_id, geo, success(bool)
  - MFS_CASHOUT: customer, account_id, amount, agent_id, geo, memo(optional)
  - PASSWORD_RESET: customer, device_id, method(str, open)
  - REMITTANCE_IN: customer, account_id, amount, source_country
  - RULES_UPDATE: rules{version,default{decision,reason},rules[{id,priority,enabled,text}]}
  - SALARY_CREDIT: customer, account_id, amount, source
  - SESSION_END: —
  - SESSION_START: config{night_start, night_end, hold_capacity_per_hour(int), gap_timeout_ms(int), accounts[{account_id,customer_id,balance}], rules}
  - SIM_SWAP: customer
  - TRANSFER: customer, account_id, amount, rail(NPSB|BEFTN|RTGS|INTERNAL), device_id, geo, counterparty{account_id,bank,name,first_seen(date|null)}, memo(optional)
  - customer block: id, segment(STUDENT|SALARIED|BUSINESS|ELDERLY|EXPAT_FAMILY|GENERAL), age_band(18-25|26-35|36-45|46-59|60+), account_age_days(int), last_active_days(int), avg_monthly_out(int, may be 0), home_geo(str)
  - first_seen when not null: `YYYY-MM-DD`.
- Rulesets from the grader are always well-formed [RL §1.1] — do not over-validate rule JSON (but do type-check enough to not crash).

## R3. Ordering, duplicates, timing [PS §6, §6.2] ⚠ core of 12+9 marks
- seq 1 = SESSION_START (sent alone, grader waits for its ACK). seq N = SESSION_END. `ts` strictly increases with seq. `received_at` is meaningless — never use it.
- Process events strictly in seq order per session. An event with seq > next_expected is **buffered and its HTTP request held open** until processed.
- Gap timeout `config.gap_timeout_ms` (1500 ms in every night). Out-of-order wave stagger ≤ 100 ms. ⚠ A late copy of a dropped event arrives **≥ 4 s after its slot was given up** → answer 409 STALE_SEQ.
- Algorithm (ASSUMPTION A3): when the hole at `next_expected` is first observed (a higher seq is buffered), deadline = arrival time of the earliest-arriving buffered event + gap_timeout_ms. On deadline: mark every missing seq from next_expected up to (lowest buffered seq − 1) as given up, advance, drain contiguous buffer, recompute deadline for the next hole using the earliest arrival among remaining buffered events.
- Duplicate (same seq, same payload): return **exactly** the stored first response (status + body), even if rules changed since — store the serialized response. Duplicate of a buffered event: wait for and return the same result.
- Same seq, different payload → 409 PAYLOAD_MISMATCH (not stored, no state change).
- seq ≤ given-up → 409 STALE_SEQ. 400s never consume a seq.
- Several nights run concurrently → one asyncio lock/condition per session; nothing global except the compile cache and session map.
- Rush hour ≈ 30 concurrent requests, often same account → processing is serialized per session by seq order, which makes the ledger race-free.
- Every request (including held ones) must answer within 8 s: 1.5 s gap + compile time must stay well below.

## R4. Ledger [PS §10.1, §10.4, §10.5]
- Money-in: SALARY_CREDIT, REMITTANCE_IN. Money-out: TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY.
- available = opening + credits − approved debits − open hold reservations.
- APPROVE out → debit. HOLD → reserve (lowers available). DECLINE → nothing.
- Money-in always credited, ⚠ even into a frozen account.
- ⚠ Approved INTERNAL transfer credits the receiving A- account immediately (even if frozen). Held INTERNAL credits receiver only on LEGIT verdict.
- ANALYST_VERDICT on ref_seq whose stored decision is HOLD and still open: FRAUD → release reservation; LEGIT → capture (final debit; available unchanged since already reserved) + INTERNAL receiver credit. Anything else (not a HOLD, already resolved, never processed, given up, future seq, non-money): no money effect.
- ⚠ FRAUD verdict on a TRANSFER (any decision, including declined at step 2/3) → mark `counterparty.account_id` as confirmed fraud for all later transfers. Needs the stored event payload; if ref was never processed, no mark. Repeats change nothing.
- FREEZE lasts the whole night; later money-out from it → DECLINE ACCOUNT_FROZEN at step 2.
- Verdict response is the plain ACK.

## R5. Decision pipeline [PS §10.2, §10.3] (money events only; first producing step wins, except 5–7 always follow 4)
1. Money-in → credit, APPROVE, `["NONE"]`, matched [], actions [], no rules, no facts (facts may be `{}`/omitted), balance_after = new available.
2. Account frozen → DECLINE `["ACCOUNT_FROZEN"]`, matched [], actions [].
3. available < amount → DECLINE `["INSUFFICIENT_FUNDS"]`, matched [], actions [].
4. Rule engine (live ruleset). Compute facts here only.
5. Decision HOLD and capacity for the event's **Dhaka date+hour** (key `ts[:13]`) used up → APPROVE, reason_codes `["HOLD_CAPACITY_EXCEEDED"]`, matched_rules unchanged. Only final HOLDs consume capacity; capacity never returns within the hour.
6. Final DECLINE and **any** matched DECLINE rule has freeze → actions `[{"type":"FREEZE","account_id":acct}]`, freeze. Else `[]`.
7. Apply money effect, set balance_after, store response.
- Steps 2/3 responses are stored and replayed like any other. They do not compute facts (facts `{}` or omitted).
- ⚠ Decision combination when several rules match is not spelled out — see PLAN A1 (one policy function).
- No rule matched → default decision; reason_codes `[default.reason]`.
- Rule order: priority ascending, ties by id in code-point order (plain Python string sort). `enabled:false` → skipped entirely. A matching rule with stop → no later rule evaluated.
- Failed SESSION_START compile → night exists with accounts/config but no rules (default only). Failed RULES_UPDATE → previous ruleset stays.

## R6. facts output [PS §8.2] ⚠ 18 marks
- For every response that reached step 4: include every **built-in fact and feature** read by **any enabled rule of the live ruleset** (⚠ including rules after a stop rule, and rules that did not match), value computed for this event, `null` when missing.
- Do **not** include `event.*` keys, facts of disabled rules, or features no rule reads. Unknown keywords: omit (or null).
- Each value graded separately → exact integers/booleans/strings.

## R7. Condition semantics [RL §1.3–1.4] ⚠
- eq/neq: same JSON type, strings exact. gt/gte/lt/lte: fact and value must be numbers (⚠ bool is NOT a number). in/not_in: element of a different type never equals. contains_any: fact must be string; NFC + lower both sides; substring; empty list false; "" element matches any present string.
- For every op except is_missing: missing/null/wrong type → **false** (including neq and not_in). `not` then flips it (intended).
- all [] → true; any [] → false. Unknown fact keyword → missing.
- Python: implement `same_type(a,b)` as `type(a) is type(b)` after mapping, and `is_number(x) = isinstance(x,int) and not isinstance(x,bool)`. Distinct counts key on `(type(v).__name__, v)`.

## R8. Built-in facts [RL §1.5]
| Keyword | Type | Applies | Value |
|---|---|---|---|
| account.balance | int | money-out | available balance just before this event |
| txn.hour | int | money-out | `int(ts[11:13])` (ts already in +06:00) |
| txn.geo_is_home | bool | money-out with geo (TRANSFER, MFS_CASHOUT) | `geo == customer.home_geo` exact; missing otherwise |
| txn.amount_pct_of_monthly_avg | int | money-out | `amount*100 // max(1, avg_monthly_out)` |
| counterparty.is_new | bool | TRANSFER | `first_seen is None` |
| counterparty.first_seen_days | int | TRANSFER, first_seen not null | `(date(ts[:10]) - date(first_seen)).days` |
| counterparty.confirmed_fraud | bool | TRANSFER | payee in confirmed-fraud set (false if not) |
| counterparty.mins_since_beneficiary_add | int | TRANSFER | floor minutes since latest earlier BENEFICIARY_ADD of same customer with beneficiary.account_id == counterparty.account_id; missing if never |
- `event.<path>`: dotted path into the current event; absent or null → missing; "" is present. Event-field keywords listed in RL §2.

## R9. Features [RL §1.6, §2] ⚠
General: history = every valid, non-duplicate event already **processed** this night in seq order, any decision, any type (including declined, steps 2/3 events, non-money events). Not lost/invalid/duplicate. Window "W minutes before" = ts in `[t−W, t]` inclusive. "Since" = whole minutes floor. Key must match the current event's key; if current event lacks the key → feature missing; past events lacking key never count. "Current counts if it qualifies" (marked INC below) means include the current event when it is of a counted type (and passes filter). Features computed only at step 4. Features see history from before the RULES_UPDATE that introduced them.

Notation: OUT = {TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY}. Empty value: 0 for count/sum, missing for max/last/mins_since.

| Keyword | Agg | Types | Key | Filter | W | INC |
|---|---|---|---|---|---|---|
| f.agents_90m | distinct agent_id | MFS_CASHOUT | account_id | – | 90 | yes |
| f.bills_20m | count | BILL_PAY | account_id | – | 20 | no |
| f.card_30m | count | CARD_TXN | card_id | – | 30 | no |
| f.card_cnt_5m | count | CARD_TXN | card_id | – | 5 | no |
| f.card_count_10m | count | CARD_TXN | card_id | – | 10 | no |
| f.card_max_120m | max amount | CARD_TXN | card_id | – | 120 | yes |
| f.card_max_30m | max amount | CARD_TXN | card_id | – | 30 | no |
| f.card_txn_15m | count | CARD_TXN | card_id | – | 15 | no |
| f.cash_count_60m | count | MFS_CASHOUT | customer.id | – | 60 | no |
| f.cash_max_45m | max amount | MFS_CASHOUT | account_id | – | 45 | no |
| f.cashouts_10m | count | MFS_CASHOUT | account_id | – | 10 | no |
| f.cp_senders_30m | distinct account_id | TRANSFER | counterparty.account_id | – | 30 | yes |
| f.cust_amt_60m | sum amount (skip no-amount) | TRANSFER, LOGIN | customer.id | – | 60 | no |
| f.dev_big_60m | count | TRANSFER, MFS_CASHOUT | device_id | amount ≥ 10000 | 60 | no |
| f.dev_fail_30m | count | LOGIN | device_id | success == false | 30 | no |
| f.dev_people_60m | distinct customer.id | LOGIN, TRANSFER | device_id | – | 60 | no |
| f.devices_60m | distinct device_id | LOGIN | customer.id | – | 60 | no |
| f.failed_25m | count | LOGIN | customer.id | success == false | 25 | no |
| f.failed_logins_{20,30,45,60}m | count | LOGIN | customer.id | success == false | N | no |
| f.last_memo | memo of latest | TRANSFER | account_id | – | ∞ | no |
| f.last_out_memo | memo of latest | TRANSFER, MFS_CASHOUT | account_id | – | ∞ | no |
| f.last_reset_method | method of latest | PASSWORD_RESET | customer.id | – | ∞ | no |
| f.mins_since_device_change | mins since latest | DEVICE_CHANGE | customer.id | – | ∞ | no |
| f.mins_since_fail | mins since latest | LOGIN | customer.id | success == false | ∞ | no |
| f.mins_since_login | mins since latest | LOGIN | customer.id | success == true | ∞ | no |
| f.mins_since_out | mins since latest | OUT | account_id | – | ∞ | no |
| f.mins_since_reset | mins since latest | PASSWORD_RESET | customer.id | – | ∞ | no |
| f.mins_since_sim_swap | mins since latest | SIM_SWAP | customer.id | – | ∞ | no |
| f.new_device | new_device_id of latest | DEVICE_CHANGE | customer.id | – | ∞ | no |
| f.out_cnt_60m | count | OUT | account_id | – | 60 | no |
| f.out_count_{10,15,20,25,30}m | count | OUT | account_id | – | N | no |
| f.out_new_sum_90m | sum amount | TRANSFER | account_id | counterparty.first_seen missing/null | 90 | no |
| f.out_sum_30m_inc | sum amount | OUT | account_id | – | 30 | yes |
| f.out_sum_{15,30,60,90}m | sum amount | OUT | account_id | – | N | no |
| f.payers_60m | distinct account_id | TRANSFER | counterparty.account_id | – | 60 | no |
| f.senders_15m | distinct account_id | TRANSFER | counterparty.account_id | – | 15 | yes |
| f.senders_to_cp_60m | distinct account_id | TRANSFER | counterparty.account_id | – | 60 | yes |
| f.small_card_10m | count | CARD_TXN | card_id | amount ≤ 100 | 10 | no |
| f.tr_max_60m | max amount | TRANSFER | account_id | – | 60 | no |

- "Latest earlier event … missing if that event has no memo/method/new_device_id": take the latest qualifying event first, *then* read its field (do not skip to an older one that has a memo).
- Key fields by event: account_id (money events), customer.id (all customer events), card_id (CARD_TXN), device_id (TRANSFER, LOGIN, PASSWORD_RESET — ⚠ not MFS_CASHOUT, not DEVICE_CHANGE), counterparty.account_id (TRANSFER). E.g. f.dev_big_60m on an MFS_CASHOUT → current event has no device_id → missing.
- Windows not in the table (e.g. f.out_count_40m) do not exist → missing; never compute them.
- Implementation: one generic `aggregate(spec, history, event)` driven by this table (a dict of FeatureSpec), plus regex for `{N}` families with allowed N sets. Do not hand-write 40 functions.

## R10. Rule language & compilation [RL §1.1, §1.7, §1.8]
- Ruleset JSON: version, default{decision,reason}, rules[{id, priority, enabled, text}]. Text → `when` condition, `then{decision, reason, freeze}`, `stop`.
- Desk conventions (use verbatim in the prompt): gte "X or more/at least X"; lte "X or less/no more than X"; gt "more than X"; lt "less than X"; neq "is not equal to / is something other than"; not "it is not the case that …"; is_missing "is missing or null"; in "is one of"; not_in "is none of"; contains_any "contains any of these, ignoring case"; all "both…and / all of these / three things:"; any "either…or / any one of these". Numbers in digits exactly (negatives possible). Quoted strings exact (case, spaces, Bangla). Enum values in plain words map to exactly one value ("sent by RTGS", "elderly customers" → ELDERLY, "aged 60 or more" → "60+" — ⚠ that is `eq "60+"` on age_band, not a numeric gte). Type named when it differs ("the number 1" → integer 1 even on a boolean fact, which then never matches — keep it!). Empty lists/groups said explicitly.
- Outcome words: approve/hold/decline; reasons "as an account takeover"→ACCOUNT_TAKEOVER, "as mule activity"→MULE_ACTIVITY, "as a social engineering scam"→SOCIAL_ENGINEERING_SCAM, "as card testing"→CARD_TESTING, "as a dormant reactivation"→DORMANT_REACTIVATION, "with no fraud reason"→NONE. "freeze the account" → freeze true (else false). "don't check any further rules" → stop true; "keep checking the rest" → stop false.
- "Outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the N minutes before this one" → f.out_count_Nm. Text may mention undefined things (risk score, odd windows) → compile to a leaf with an unknown fact name (evaluates missing). ⚠ Never fail compilation for that.
- Compile counts toward the 8 s limit. Success → ACK. Failure → 422, consumes turn.
- Reference example (Night 0, R-2) — use as few-shot: see RL §1.7 text and compiled output (copied into phases/P4).

## R11. Scoring [PS §11]
Facts & features 18, Rule engine 14, Concurrency 12, Out-of-order 12, Consequences 12, Ledger 10, Idempotency 9, Validation 7, Isolation 6. Per-dimension marks = marks × passed/total checks. Graded against your own night (no cascading penalty). Taka score = Saved_you / Saved_correct clamped [0,1]; ⚠ applying the official rules exactly scores 1 — never add your own fraud logic. Ties: total Taka saved, then explanation video.

## R12. Ops [PS §12, §13]
Up 48 h (until 12 Dec 10 PM). Several nights at once, bursts ≈ 30. Submit: base URL, GitHub repo (public or shared with organiser account), explanation video. No commits/redeploys after 10 PM.
