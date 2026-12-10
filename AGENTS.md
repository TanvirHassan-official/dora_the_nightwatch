# Agent instructions (Claude Code, Codex, Antigravity)

Build Night Watch one phase at a time. Before writing code read, in order:
1. `docs/PLAN.md` (architecture, interfaces, time budget, cut-lines, security)
2. `docs/REQUIREMENTS.md` (verified spec digest; the organiser PDFs win on conflict)
3. Your phase file in `docs/phases/` (scope, files, acceptance tests, commit gate)

Rules:
- Only touch the files your phase lists. Keep the interfaces in PLAN §2 unchanged (other tracks depend on them).
- Never add fraud logic of your own: apply the live rules exactly.
- Never let FastAPI validate request bodies; never return a non-JSON body; every request answers in < 8 s.
- One uvicorn worker. No eval/exec. Secrets only from environment variables.
- Python trap: `bool` is a subclass of `int`. Use `type(x) is int` for numbers; distinct counts key on `(type, value)`.
- Gate before commit: `pytest -q` green (this phase + earlier), no secrets in the diff, phase smoke test passes.
  Commit as `phase-N: <title>`, push, confirm the deploy's /health.
- `tests/fixtures/Night_Watch_Night_0.json` is ground truth: seq 6 must match its expected body exactly.
