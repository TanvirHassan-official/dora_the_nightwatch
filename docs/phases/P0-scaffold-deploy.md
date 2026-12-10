# P0 — Scaffold, /health, stub /decide, deploy (Track A, 15 min)

Goal: a live HTTPS URL that passes health and never returns non-JSON. Deploy NOW; everything later is redeploys.

## Scope
- Repo skeleton per PLAN §2 (empty modules with docstrings are fine).
- `app/main.py`: FastAPI(docs_url=None, redoc_url=None, openapi_url=None).
  - `GET /health` → `{"status":"ok"}`.
  - `POST /decide`: read raw bytes; if > 262144 bytes → 400 MALFORMED_JSON (no spec code exists for oversize; grader never sends one); parse with `json.loads(body, parse_constant=_reject)`; not a dict → 400 MALFORMED_JSON; else return the plain ACK (temporary).
  - Global exception handler: any uncaught exception → 200 plain ACK for now (later phases replace with per-type safe fallback). Never a 500 HTML page.
  - Override FastAPI's RequestValidationError handler → 400 `{"error":"MALFORMED_JSON"}` (defensive).
- `app/config.py`: read env `COMPILER_MODEL` (default `claude-opus-5-5`), `ANTHROPIC_API_KEY` (optional at this phase), `MAX_BODY_BYTES`, `REQUEST_DEADLINE_S=7.0`, `LLM_TIMEOUT_S=5.0`.
- `requirements.txt` pinned: fastapi, uvicorn[standard], anthropic, pytest, httpx.
- `Dockerfile`: python:3.12-slim, non-root user, `CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --timeout-keep-alive 75`.
- `.gitignore` (.env, __pycache__, .venv). `README.md` with run/deploy commands.
- Deploy to Render/Railway (single instance, always on). Set `ANTHROPIC_API_KEY` in the platform env UI. Add an UptimeRobot ping to `/health` every 5 min if the tier can sleep.

## Files
`app/__init__.py, app/main.py, app/config.py, Dockerfile, requirements.txt, .gitignore, README.md, tests/test_health.py`

## Acceptance tests
- `GET /health` → 200, body exactly `{"status":"ok"}`.
- `POST /decide` with body `not json` → 400 `{"error":"MALFORMED_JSON"}`; with `[1,2]` → 400 MALFORMED_JSON; with `NaN` → 400 MALFORMED_JSON; with `{}` → 200 JSON (stub).
- Live URL: `curl -s https://<url>/health` returns ok.

## Commit gate
pytest green · no secrets in diff · live /health OK · commit `phase-0: scaffold and deploy`.
