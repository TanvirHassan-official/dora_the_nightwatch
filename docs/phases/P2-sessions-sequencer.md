# P2 — Sessions, sequencer, idempotency, isolation (Track A, 20 min) — OOO 12 + Idempotency 9 + Isolation 6 + Concurrency

Read REQUIREMENTS R3 first. This is the highest-risk module: write tests first.

## State (`session/state.py`)
```python
@dataclass
class StoredResponse: fingerprint: str; status: int; body: dict   # body stored as built; replay returns it verbatim
@dataclass
class SessionState:
    session_id: str; config: dict; gap_timeout_s: float; hold_cap: int
    accounts: dict[str, Account]            # account_id -> Account(balance:int available, customer_id, frozen:bool)
    ruleset: CompiledRuleset | None         # None = defaults only
    default: dict                           # {"decision","reason"} of the live/last ruleset JSON
    next_seq: int = 1                       # next seq to process
    processed: dict[int, StoredResponse]
    given_up: set[int]
    pending: dict[int, Pending]             # seq -> Pending(event, fingerprint, arrival_monotonic, future, compile_task|None)
    history: list[dict]                     # processed valid events in seq order (+ indexes, see P3)
    events_by_seq: dict[int, dict]          # for verdicts
    holds: dict[int, Hold]                  # ref_seq -> Hold(account_id, amount, internal_to|None, open:bool)
    hold_used: dict[str, int]               # "YYYY-MM-DDTHH" -> count
    confirmed_fraud: set[str]
    lock: asyncio.Lock; wake: asyncio.Event / Condition
    ended_at: float | None; last_touch: float
```

## Store (`session/store.py`)
- `dict[str, SessionState]`, global; created only by a valid SESSION_START (seq must be 1; otherwise INVALID_FIELD).
- SESSION_START for an existing session_id: treat as a seq-1 duplicate (same fingerprint → replay ACK/422; different → 409 PAYLOAD_MISMATCH).
- Non-SESSION_START with unknown session → 400 UNKNOWN_SESSION.
- UNKNOWN_ACCOUNT check here (before sequencing): money event account_id not in accounts, or TRANSFER rail INTERNAL with counterparty.account_id not in accounts.
- Eviction task every 60 s: drop sessions 30 min after SESSION_END processed or 3 h idle. Cap 5 000 sessions (evict oldest idle first).

## Sequencer (`session/sequencer.py`) — algorithm
`fingerprint = sha256(json.dumps({k:v for k,v in body.items() if k != "received_at"}, sort_keys=True, separators=(",",":"), ensure_ascii=False))` (ASSUMPTION A2).

`async def submit(state, event, fp)` under `state.lock`:
1. `seq in processed` → same fp: return stored (status, body). Different → 409 PAYLOAD_MISMATCH.
2. `seq in given_up` or `seq < next_seq` (and not processed) → 409 STALE_SEQ.
3. `seq in pending` → same fp: await the existing future (release lock while waiting). Different → 409 PAYLOAD_MISMATCH.
4. Else register `Pending(event, fp, arrival=monotonic(), future)`; if type is RULES_UPDATE start its compile task now (P4 hook: `pending.compile_task = asyncio.create_task(compiler.compile_ruleset(...))` — compile against the ruleset in force *at its turn* for fallback: pass previous lazily, see P4).
5. `drain(state)`: while `next_seq in pending`: pop, `status, body = await process_at_turn(state, ev)` (pipeline is sync; only RULES_UPDATE awaits its compile task), store into `processed` (only if status != 400), append to history (P3 does this inside pipeline), set future result, `next_seq += 1`.
6. If our own future is not done: wait on it with a timeout loop: compute `deadline = min(p.arrival for p in pending.values()) + gap_timeout_s`; `await asyncio.wait_for(shield(future), timeout=max(0, deadline - now))`. On timeout (re-acquire lock): if the hole still exists and the deadline passed → `skip = range(next_seq, min(pending))` → add to `given_up`, `next_seq = min(pending)`, `drain()`. Loop until our future is done. ⚠ Exactly one waiter performs the skip (check under lock).
7. Hard safety: if total wait > 7.0 s (should never happen), give up the hole anyway and drain.
- SESSION_END is processed like any event (plain ACK) and marks `ended_at`.
- Process each event inside `try/except`: an exception must still produce a stored response Rule: the pipeline itself wraps step 4 (facts + rule evaluation) in try/except and on failure behaves as "no rule matched" (default decision, facts `{}`), then continues steps 5–7 normally — so ledger effects stay consistent. The sequencer's outer try/except is a last resort: non-money → plain ACK; money → re-run pipeline with rules disabled. Never leave a future unresolved (that hangs requests).

Concurrency: all mutations happen under the session lock at the event's turn → the ledger is race-free for the "30 simultaneous withdrawals" rush. Different sessions never share a lock.

## Files
`app/session/state.py, store.py, sequencer.py`, wire into `app/main.py`. Until P3 lands, `process_at_turn` returns the plain ACK for non-money and a placeholder money response.

## Acceptance tests (`tests/test_sequencer.py`, use `httpx.AsyncClient(app=...)` + `asyncio.gather`; set gap_timeout_ms small, e.g. 200, in tests)
- In-order 1..5 → all 200, processed in order.
- Send 1, then 3 and 2 concurrently (3 first) → both answered; processing order recorded = 2,3.
- Lost seq: send 1, 2, 4 → request for 4 answers after ≈ gap timeout (not before 0.9× gap); then send 3 → 409 STALE_SEQ.
- Hole + two buffered: 1, then 4 and 3 arrive, 2 never → after timeout 3 then 4 processed; 2 later → STALE_SEQ.
- Duplicate of a processed seq (same payload, different received_at) → identical body; changed amount → 409 PAYLOAD_MISMATCH; state unchanged after the 409.
- Duplicate while buffered → both requests get the same body.
- 400 event at seq 3 does not consume: then valid seq 3 processes normally.
- Unknown session → 400 UNKNOWN_SESSION; INTERNAL to unknown A- account → 400 UNKNOWN_ACCOUNT.
- Isolation: two sessions with the same account ids and seqs run concurrently; balances independent.
- Every request finishes < 8 s in all tests (assert elapsed).

## Commit gate
P0–P2 tests green · deploy · live smoke: SESSION_START then SESSION_END via curl → two ACKs · commit `phase-2: sequencer and idempotency`.
