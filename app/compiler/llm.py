"""P4c: the only module that calls the LLM provider API. translate(text) -> raw model text."""
import asyncio
import json
import logging
import os
import re

import httpx

from app import config
from app.compiler.ast_validator import CompileError
from app.compiler.prompt import SYSTEM_PROMPT

log = logging.getLogger("nightwatch")

_CLIENT: httpx.AsyncClient | None = None
_CLIENT_LOOP: asyncio.AbstractEventLoop | None = None
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class TransientCompileError(Exception):
    """Retryable upstream error (e.g. HTTP 429 or 5xx)."""


def _get_api_key() -> str:
    key = (os.getenv("GEMINI_KEY") or os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_KEY not configured")
    return key


def _get_model() -> str:
    model = (config.COMPILER_MODEL or _DEFAULT_GEMINI_MODEL).strip()
    if model.startswith("claude-") or model in ("gemini-2.5-flash", "gemini-2.5-flash-lite"):
        log.warning("replacing unsupported model %s with %s", model, _DEFAULT_GEMINI_MODEL)
        return _DEFAULT_GEMINI_MODEL
    return model


def _get_client() -> httpx.AsyncClient:
    global _CLIENT, _CLIENT_LOOP
    loop = asyncio.get_running_loop()
    if _CLIENT is None or _CLIENT.is_closed or _CLIENT_LOOP is not loop:
        _CLIENT = httpx.AsyncClient(timeout=config.LLM_TIMEOUT_S)
        _CLIENT_LOOP = loop
    return _CLIENT


def _reject_constant(_name: str) -> None:
    raise ValueError("non-finite number")


def extract_json_object(raw: str) -> dict:
    """Extract the first JSON object from model text without eval."""
    text = raw.strip()
    m = _FENCE_RE.search(text)
    if m:
        text = m.group(1).strip()
    idx = text.find("{")
    if idx == -1:
        raise CompileError("no JSON object in model response")
    try:
        obj, _ = json.JSONDecoder(parse_constant=_reject_constant).raw_decode(text, idx)
    except (ValueError, RecursionError) as exc:
        raise CompileError(f"invalid JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise CompileError("root JSON is not an object")
    return obj


async def translate(
    text: str,
    timeout_s: float | None = None,
    retry_error: str | None = None,
) -> str:
    """Call Gemini API to translate one English rule text into raw JSON text."""
    api_key = _get_api_key()
    model = _get_model()
    client = _get_client()

    user_content = f"<rule_text>{text}</rule_text>"
    if retry_error:
        user_content += (
            f"\nPrevious output failed validation ({retry_error}). "
            "Fix the JSON structure and output ONLY valid JSON."
        )

    gen_cfg: dict = {
        "temperature": 0.0,
        "maxOutputTokens": 4000,
        "responseMimeType": "application/json",
    }
    if "3.5" in model:
        gen_cfg["thinkingConfig"] = {"thinkingLevel": "minimal"}
    elif "2.5" in model:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}

    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_content}]}],
        "generationConfig": gen_cfg,
    }

    resp = await client.post(
        _GEMINI_URL.format(model=model),
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json=payload,
        timeout=timeout_s if timeout_s is not None else config.LLM_TIMEOUT_S,
    )
    if resp.status_code in (429, 500, 502, 503, 504):
        raise TransientCompileError(f"Gemini HTTP {resp.status_code}")
    if resp.status_code != 200:
        raise RuntimeError(f"Gemini HTTP {resp.status_code}")

    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise CompileError("no candidates returned by Gemini")
    parts = candidates[0].get("content", {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
