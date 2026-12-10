# P5 — Integration + Night 0 replay (all tracks, 15 min)

## Scope
1. Merge tracks: `sequencer.process_at_turn` → `pipeline.process`; SESSION_START/RULES_UPDATE → `compiler.service`.
2. `tests/test_night0_replay.py`: load `tests/fixtures/Night_Watch_Night_0.json`; for each delivery in file order (`wave == "seq"` → send and await; consecutive deliveries with `wave == "ooo"` and the same `block` → send concurrently in file order with ~50 ms stagger, i.e. seq 4 then seq 3; seq 4 must not be given up), POST to the app and compare **status + every graded field** (decision, reason_codes, matched_rules, actions, balance_after, each facts value, error code) with the expected body. Ignore `explanation`. Print a per-field diff table.
3. Fix diffs. Most likely causes, in order: policy (A1 — flip `REASON_MODE`), facts set (rules after stop, disabled rules, event.* leakage), feature windows/INC, fingerprint (A2), balance_after on DECLINE (A5).
4. Load test: 3 sessions × 30 concurrent same-account TRANSFERs → no negative available balance, all < 8 s, sum of approved ≤ opening balance.
5. Fuzz-lite: 200 random malformed bodies → always JSON, never 500.

Night 0 covers only one matched rule and no duplicates, lost events or errors, so also add synthetic cases in this test (reuse the P2/P3 tests): resend seq 6 with a new received_at → identical body; resend seq 6 with amount 16000 → 409 PAYLOAD_MISMATCH; drop seq 3 → seq 4 answered after ~1.5 s, then seq 3 → 409 STALE_SEQ.

## Commit gate
Night 0 replay 100 % on graded fields (or each remaining diff explained in README as a deliberate spec reading) · load test green · commit `phase-5: integration and night 0` · deploy.
