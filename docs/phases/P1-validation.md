# P1 — Validation & error contract (Track A, 20 min) — 7 marks + protects every other check

Read REQUIREMENTS R1, R2 first.

## Scope
- `domain/constants.py`: EVENT_TYPES (15), MONEY_IN = {SALARY_CREDIT, REMITTANCE_IN}, MONEY_OUT = {TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY}, enums RAILS, ENTRY_MODES, VERDICTS, SEGMENTS, AGE_BANDS, DECISIONS, REASONS, error codes.
- `domain/errors.py`: `class ApiError(Exception): status:int; code:str`.
- `validation/schemas.py`: declarative table, e.g. `FIELDS["TRANSFER"] = [("customer", CUSTOMER), ("account_id", STR), ("amount", POS_INT), ("rail", enum(RAILS)), ("device_id", STR), ("geo", STR), ("counterparty", COUNTERPARTY), ("memo", OPT_STR)]`. Nested specs for customer/counterparty/merchant/beneficiary/config/rules.
- `validation/validator.py`: `validate(obj) -> dict`.
  - Primitive checkers: `is_int(x) = type(x) is int` (rejects bool and float), `is_str`, `is_bool = type(x) is bool`, `is_ts` (regex `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$` + `datetime.fromisoformat` succeeds), `is_date` (`YYYY-MM-DD` real date).
  - Order: `type` absent/null → MISSING_FIELD; type not str or not in EVENT_TYPES → UNKNOWN_TYPE (non-str type: INVALID_FIELD is also defensible; pick UNKNOWN_TYPE only for str values not in set). Then envelope fields, then type fields, presence before value. Absent or `None` → MISSING_FIELD except `memo` (absent/null OK; if present must be str) and `counterparty.first_seen` (key must exist; null OK; else valid date).
  - amount: `is_int and > 0` else INVALID_FIELD. seq: int ≥ 1. hold_capacity_per_hour, gap_timeout_ms: int ≥ 0. accounts: non-empty list of {account_id str, customer_id str, balance int}.
  - Ruleset (SESSION_START config.rules, RULES_UPDATE rules): light check only — dict with version, default{decision,reason}, rules list of {id str, priority int, enabled bool, text str}. Grader rulesets are always well-formed; this only prevents crashes.
  - Never echo input in errors.
- `main.py` wiring: body → parse → `validate` → (session/account checks come in P2) → stub ACK. Map ApiError → `JSONResponse({"error": code}, status)`.

## Out of scope
UNKNOWN_SESSION, UNKNOWN_ACCOUNT, 409s (P2, they need state).

## Acceptance tests (`tests/test_validation.py`, table-driven, one problem per case)
- Valid sample of every one of the 15 types passes (build fixtures in `tests/fixtures/events.py`, reuse in later phases; base TRANSFER = PS §7.8 example).
- Each required field removed → MISSING_FIELD; each set to null → MISSING_FIELD (except memo, first_seen).
- memo absent / null → passes. first_seen key absent → MISSING_FIELD; null → passes; "2026-13-01" → INVALID_FIELD.
- amount `0`, `-5`, `10.5`, `10.0`, `"100"`, `true` → INVALID_FIELD. amount `2**40` → passes.
- rail "SWIFT" → INVALID_FIELD; entry_mode "ATM" → INVALID_FIELD; verdict "MAYBE" → INVALID_FIELD; success "true" → INVALID_FIELD.
- ts `2026-12-10T23:20:00Z`, `2026-12-10 23:20:00+06:00`, `2026-12-10T23:20:00.5+06:00`, `2026-02-30T10:00:00+06:00` → INVALID_FIELD.
- type "FOO" → UNKNOWN_TYPE; type missing → MISSING_FIELD.
- Unknown extra fields anywhere → ignored (passes).

## Commit gate
All P0+P1 tests green · deploy · live `curl -X POST <url>/decide -d '{"session_id":"x"}'` → 400 MISSING_FIELD · commit `phase-1: validation`.
