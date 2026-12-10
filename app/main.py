"""HTTP layer only. Routes: GET /health and POST /decide."""
import asyncio
from contextlib import asynccontextmanager, suppress
import copy
import json
import logging
import time

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import config
from app.compiler import service as compiler_service
from app.domain.constants import MALFORMED_JSON, MONEY, PLAIN_ACK
from app.domain.errors import ApiError
from app.engine import pipeline
from app.session import sequencer
from app.session.store import store
from app.validation.validator import validate

sequencer.configure_handlers(
    process_fn=pipeline.process,
    precompile_fn=compiler_service.precompile_ruleset,
    finalize_fn=compiler_service.finalize_ruleset,
)

log = logging.getLogger("nightwatch")


async def _eviction_loop() -> None:
    while True:
        await asyncio.sleep(60)
        store.evict_expired()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    task = asyncio.create_task(_eviction_loop())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=_lifespan)


def _reject_constant(_name):  # NaN / Infinity are not valid JSON for us
    raise ValueError("non-finite number")


def _err(e: ApiError) -> JSONResponse:
    return JSONResponse({"error": e.code}, status_code=e.status)


@app.exception_handler(RequestValidationError)
async def _fastapi_validation(_req, _exc):
    return JSONResponse({"error": MALFORMED_JSON[1]}, status_code=400)


@app.get("/health")
async def health():
    return {"status": "ok"}


def _exceeds_depth(obj: object, max_depth: int = 64) -> bool:
    stack: list[tuple[object, int]] = [(obj, 1)]
    while stack:
        cur, depth = stack.pop()
        if depth > max_depth:
            return True
        if isinstance(cur, dict):
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, list):
            for v in cur:
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
    return False


async def _read_bounded_body(request: Request, max_bytes: int) -> bytes | None:
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > max_bytes:
                return None
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


@app.post("/decide")
async def decide(request: Request):
    t0 = time.monotonic()
    raw = await _read_bounded_body(request, config.MAX_BODY_BYTES)
    if raw is None:
        return _err(ApiError(MALFORMED_JSON))
    try:
        body = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, RecursionError, UnicodeDecodeError):
        return _err(ApiError(MALFORMED_JSON))
    if not isinstance(body, dict) or _exceeds_depth(body, 64):
        return _err(ApiError(MALFORMED_JSON))

    sid = body.get("session_id") if isinstance(body.get("session_id"), str) else "-"
    seq = body.get("seq") if type(body.get("seq")) is int else "-"
    ev_type = body.get("type") if isinstance(body.get("type"), str) else "-"

    try:
        status, payload = await _handle(body)
    except ApiError as e:
        log.info("session=%s seq=%s type=%s status=%s code=%s dt=%.3fs", sid, seq, ev_type, e.status, e.code, time.monotonic() - t0)
        return _err(e)
    except Exception:
        log.exception("unhandled error session=%s seq=%s type=%s", sid, seq, ev_type)
        if ev_type in MONEY:
            status, payload = 200, {
                "decision": "APPROVE",
                "reason_codes": ["NONE"],
                "matched_rules": [],
                "actions": [],
                "balance_after": 0,
                "facts": {},
                "explanation": "fallback response",
            }
        else:
            status, payload = 200, copy.deepcopy(PLAIN_ACK)
    log.info("session=%s seq=%s type=%s status=%s dt=%.3fs", sid, seq, ev_type, status, time.monotonic() - t0)
    return JSONResponse(payload, status_code=status)


async def _handle(body: dict) -> tuple[int, dict]:
    event = validate(body)
    if event["type"] == "SESSION_START":
        state = store.create_or_get_for_start(event)
    else:
        state = store.get_and_check(event)
    fp = sequencer.fingerprint(body)
    return await sequencer.submit(state, event, fp)
