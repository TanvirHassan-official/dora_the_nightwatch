"""HTTP layer only. P0 is implemented; later phases replace `_handle` (see docs/phases)."""
import copy
import json
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import config
from app.domain.constants import MALFORMED_JSON, PLAIN_ACK
from app.domain.errors import ApiError
from app.validation.validator import validate

log = logging.getLogger("nightwatch")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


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


@app.post("/decide")
async def decide(request: Request):
    raw = await request.body()
    if len(raw) > config.MAX_BODY_BYTES:
        return _err(ApiError(MALFORMED_JSON))
    try:
        body = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, RecursionError, UnicodeDecodeError):
        return _err(ApiError(MALFORMED_JSON))
    if not isinstance(body, dict):
        return _err(ApiError(MALFORMED_JSON))
    try:
        status, payload = await _handle(body)
    except ApiError as e:
        return _err(e)
    except Exception:  # never a 500 page; P2 replaces with a per-type safe fallback
        log.exception("unhandled error")
        status, payload = 200, copy.deepcopy(PLAIN_ACK)
    return JSONResponse(payload, status_code=status)


async def _handle(body: dict) -> tuple[int, dict]:
    """P1: validator.validate(body). P2: store/sequencer.submit. P3/P4 plug in behind the sequencer."""
    validate(body)
    return 200, copy.deepcopy(PLAIN_ACK)
