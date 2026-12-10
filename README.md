# Night Watch — real-time fraud rule engine (RUET CSE Fest 2K27 AI Hackathon)

`GET /health` and `POST /decide`. Python 3.12 + FastAPI, in-memory state, AI-compiled rules executed by a deterministic engine.
Design: `docs/PLAN.md`. Spec digest: `docs/REQUIREMENTS.md`. Phases: `docs/phases/`.

## Run locally
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add GEMINI_KEY
uvicorn app.main:app --port 8000 --workers 1
pytest -q
```

## Deploy (Render / Railway)
Docker web service from this repo, 1 instance, always on (no sleeping tier). Env: `GEMINI_KEY` (or `GEMINI_API_KEY`), optional `COMPILER_MODEL` (default `gemini-3.5-flash-lite`).
Health check path: `/health`.

## Principle
AI translates each rule text once; Python validates the result against a closed grammar; Python executes everything.

We used Claude pro, Gemini and Antigravity.
