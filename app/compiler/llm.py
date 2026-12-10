"""P4c: the only module that imports the provider SDK. translate(text) -> raw model text."""
import json
import os
import re

import anthropic

from app import config
from app.compiler.ast_validator import CompileError
from app.compiler.prompt import SYSTEM_PROMPT

_CLIENT: anthropic.AsyncAnthropic | None = None
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def _get_client() -> anthropic.AsyncAnthropic:
    global _CLIENT
    if _CLIENT is None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise CompileError("ANTHROPIC_API_KEY not configured")
        _CLIENT = anthropic.AsyncAnthropic(
            api_key=api_key,
            timeout=config.LLM_TIMEOUT_S,
            max_retries=0,
        )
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
    """Call Anthropic Claude to translate one English rule text into raw JSON text."""
    client = _get_client()
    user_content = f"<rule_text>{text}</rule_text>"
    if retry_error:
        user_content += (
            f"\nPrevious output failed validation ({retry_error}). "
            "Fix the JSON structure and output ONLY valid JSON."
        )

    kwargs: dict = {
        "model": config.COMPILER_MODEL,
        "max_tokens": 4000,
        "system": [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": user_content}],
    }
    if config.COMPILER_EFFORT:
        kwargs["output_config"] = {"effort": config.COMPILER_EFFORT}
    if timeout_s is not None:
        kwargs["timeout"] = timeout_s

    msg = await client.messages.create(**kwargs)
    if getattr(msg, "stop_reason", None) == "refusal":
        raise CompileError("refusal")
    return "".join(b.text for b in msg.content if getattr(b, "type", None) == "text")
