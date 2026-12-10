# Night Watch — Real-Time Fraud Rule Engine

**RUET CSE Fest 2K27 AI Hackathon · Byte City (Mission 01: Night Watch)**

A real-time, per-session fraud decision service exposing `GET /health` and `POST /decide`, built with **Python 3.12 + FastAPI + Uvicorn (single worker)** and an in-memory, deterministic execution engine powered by AI-compiled rules.

## Tools & AI Stack
We built this project using:
- **Claude Pro** — design planning, specification review, and architecture verification
- **Gemini API** (`gemini-3.5-flash-lite`) — runtime translation of English fraud rules into validated rule ASTs
- **Antigravity** — agentic implementation, testing, hardening, and integration

## Core Principle
**AI translates once per rule text; Python validates against a closed grammar; Python executes everything deterministically.**
- Free-text customer fields (such as `memo`) never reach the LLM.
- Rule text is passed only inside `<rule_text>...</rule_text>` tags as untrusted data.
- LLM output is strictly JSON-parsed and structurally validated before execution (no `eval`/`exec`).

## Architecture
- `app/main.py` — FastAPI app (docs disabled), streaming 256 KB body limit, JSON depth guard (`<= 64`), `NaN`/`Infinity` rejection, metadata-only request logging, and background session eviction.
- `app/validation/` — Declarative per-type schemas and strict validation (`bool` excluded from `int`, `+06:00` ISO timestamps, `YYYY-MM-DD` dates, exact error codes).
- `app/session/` — In-memory `SessionStore` (TTL/capacity eviction, `UNKNOWN_SESSION`, `UNKNOWN_ACCOUNT`) and per-session `sequencer` (strict `seq` ordering, out-of-order buffering, `gap_timeout_ms` hole skipping, SHA-256 duplicate replay excluding `received_at`, `PAYLOAD_MISMATCH`, `STALE_SEQ`, and pre-compilation on arrival).
- `app/engine/` — Deterministic 7-step decision pipeline (`pipeline.py`), ledger (`credit`, `debit`, `reserve`, `release`, `capture`, `INTERNAL` transfers, `ANALYST_VERDICT`), strict-type AST evaluator (`evaluator.py`), severity/reason combination (`policy.py`), built-in facts (`facts.py`), table-driven `f.*` rolling-window features (`features.py`), Dhaka time helpers (`timeutil.py`), and explanation formatter (`explain.py`).
- `app/compiler/` — Machine-readable keyword registry (`registry.py`), static system prompt with desk conventions and few-shots (`prompt.py`), async Gemini REST client (`llm.py`), closed-grammar AST validator rewriting unknown facts to `unknown.*` (`ast_validator.py`), and parallel compiler service with SHA-256 LRU cache, 6.5 s deadline, validation/transient retries, and previous-rule-by-id fallback (`service.py`).

## Run Locally
```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env   # set GEMINI_KEY
uvicorn app.main:app --port 8000 --workers 1
pytest -q
```

## Deploy (Render)
Docker web service (`Dockerfile`, `python:3.12-slim`, non-root `appuser`, single Uvicorn worker `--workers 1 --timeout-keep-alive 75`):
- **Instances:** 1 (always-on, no auto-scaling, since session state is in-memory)
- **Health check path:** `/health`
- **Environment variables:**
  - `GEMINI_KEY` (or `GEMINI_API_KEY`) — required for live rule compilation
  - `COMPILER_MODEL` — optional (default `gemini-3.5-flash-lite`)
  - `COMPILER_EFFORT` — optional (default `minimal`)
  - `LLM_TIMEOUT_S` — optional (default `6.0`)

## Tests
`pytest -q` covers:
- Health, disabled docs (`/docs`, `/redoc`, `/openapi.json`), oversize/deep JSON guards (`tests/test_health.py`)
- All 15 event types & error contract (`tests/test_validation.py`)
- Ordering, OOO buffering, gap timeouts, duplicate replay, mismatch, stale seq, isolation (`tests/test_sequencer.py`)
- Strict evaluator, features, built-ins, ledger, and Night 0 golden pipeline (`tests/test_evaluator.py`, `tests/test_features.py`, `tests/test_ledger_pipeline.py`)
- Offline & live Gemini compiler (`tests/test_compiler_offline.py`, `tests/test_compiler_live.py`)
- End-to-end Night 0 replay, 3×30 concurrent load test, and 200 malformed-body fuzz checks (`tests/test_night0_replay.py`)
