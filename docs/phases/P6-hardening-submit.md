# P6 — Security pass, final deploy, submit (10 min, freeze code at 9:50 PM)

## Security checklist (tick each; fix only if < 3 min, else note in README)
- [ ] No secrets in repo/history (`git log -p | grep -i "sk-ant"` empty); `.env` ignored; key only in host env.
- [ ] `/docs`, `/redoc`, `/openapi.json` return 404.
- [ ] Body > 256 KB rejected without reading further; NaN/Infinity rejected; deeply nested JSON (depth > 64) rejected as MALFORMED_JSON (guard before `json.loads`, or catch RecursionError).
- [ ] Session cap + TTL eviction running; per-session pending cap.
- [ ] Rule text only reaches the LLM inside `<rule_text>`; LLM output only enters via `ast_validator`; no `eval/exec/pickle` anywhere (`grep -rn "eval(\|exec(" app/` empty).
- [ ] Memo never sent to the LLM, never logged in full.
- [ ] Logs: session_id, seq, type, status, latency only.
- [ ] Docker runs as non-root; deps pinned.
- [ ] Every code path returns JSON in < 8 s (internal deadline 7 s).

## Final deploy & smoke (live URL)
1. `curl https://<url>/health` → `{"status":"ok"}`.
2. Replay Night 0 against the live URL (same test, `BASE_URL` env) → matches local result.
3. Confirm single instance, always-on, pinger configured.

## Submit (before 9:58 PM)
- Base URL, GitHub repo (public, or add the organiser account as collaborator), explanation video (60–120 s screen recording: architecture diagram from PLAN §2, the AI-translates/Python-executes principle, security measures, Night 0 replay passing).
- After 10 PM: no commits, no redeploys. Keep the service up until 12 Dec 10 PM; check `/health` a few times.
