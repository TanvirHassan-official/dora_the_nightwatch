"""P4e: cache, parallel per-rule compile, 6 s deadline, fallback to previous rule with same id. 422 only as a last resort."""
import asyncio
from collections import OrderedDict
import copy
import hashlib
import logging
import time
from typing import Any

from app import config
from app.compiler import llm
from app.compiler.ast_validator import CompileError, validate_ast

log = logging.getLogger("nightwatch")

COMPILER_VERSION = "1"
_MAX_CACHE = 5000
CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()


def _cache_key(text: str) -> str:
    return hashlib.sha256(f"{COMPILER_VERSION}\n{text}".encode("utf-8")).hexdigest()


def _cache_get(key: str) -> dict[str, Any] | None:
    hit = CACHE.get(key)
    if hit is not None:
        CACHE.move_to_end(key)
        return copy.deepcopy(hit)
    return None


def _cache_put(key: str, ast: dict[str, Any]) -> None:
    CACHE[key] = copy.deepcopy(ast)
    CACHE.move_to_end(key)
    while len(CACHE) > _MAX_CACHE:
        CACHE.popitem(last=False)


async def compile_rule(text: str, deadline: float, rule_id: str = "-") -> dict[str, Any] | None:
    """Compile a single rule text with process-wide cache, deadline, and 1 validation retry."""
    key = _cache_key(text)
    cached = _cache_get(key)
    if cached is not None:
        log.info("compile rule=%s cache=hit", rule_id)
        return cached

    t0 = time.monotonic()
    retry_error: str | None = None
    for attempt in range(2):
        rem = deadline - time.monotonic()
        if rem <= 0.1:
            break
        timeout_s = min(config.LLM_TIMEOUT_S, rem)
        try:
            raw = await asyncio.wait_for(
                llm.translate(text, timeout_s=timeout_s, retry_error=retry_error),
                timeout=rem,
            )
            obj = llm.extract_json_object(raw)
            ast = validate_ast(obj)
            _cache_put(key, ast)
            log.info(
                "compile rule=%s cache=miss attempt=%s ok=true dt=%.3fs",
                rule_id,
                attempt + 1,
                time.monotonic() - t0,
            )
            return ast
        except (CompileError, ValueError) as exc:
            retry_error = str(exc)
            log.warning(
                "compile rule=%s attempt=%s validation_error=%s",
                rule_id,
                attempt + 1,
                retry_error,
            )
            if deadline - time.monotonic() <= 0.3:
                break
        except llm.TransientCompileError as exc:
            log.warning(
                "compile rule=%s attempt=%s transient=%s",
                rule_id,
                attempt + 1,
                exc,
            )
            if deadline - time.monotonic() <= 1.0:
                break
            await asyncio.sleep(0.25)
        except Exception as exc:
            log.warning(
                "compile rule=%s attempt=%s error=%s",
                rule_id,
                attempt + 1,
                type(exc).__name__,
            )
            break

    log.warning("compile rule=%s cache=miss ok=false dt=%.3fs", rule_id, time.monotonic() - t0)
    return None


async def precompile_ruleset(rs: dict[str, Any], deadline: float) -> dict[str, dict[str, Any] | None]:
    """Compile all enabled rules in parallel on arrival."""
    enabled = [r for r in rs.get("rules", []) if r.get("enabled") is True]
    if not enabled:
        return {}
    results = await asyncio.gather(
        *(compile_rule(r["text"], deadline, rule_id=r["id"]) for r in enabled)
    )
    return {r["id"]: ast for r, ast in zip(enabled, results)}


def finalize_ruleset(
    rs: dict[str, Any],
    precompiled: dict[str, dict[str, Any] | None],
    previous: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Merge compiled rules with previous-by-id fallback; return None only if nothing survived."""
    enabled = [r for r in rs.get("rules", []) if r.get("enabled") is True]
    if not enabled:
        return {
            "version": rs["version"],
            "default": dict(rs["default"]),
            "rules": [],
        }

    prev_by_id = {r["id"]: r for r in previous.get("rules", [])} if previous else {}
    compiled_rules: list[dict[str, Any]] = []
    compiled_count = 0
    reused_count = 0

    for r in enabled:
        rid = r["id"]
        ast = precompiled.get(rid)
        if ast is not None:
            compiled_rules.append({
                "id": rid,
                "priority": r["priority"],
                "enabled": True,
                **copy.deepcopy(ast),
            })
            compiled_count += 1
        elif rid in prev_by_id:
            prev_rule = copy.deepcopy(prev_by_id[rid])
            prev_rule["priority"] = r["priority"]
            prev_rule["enabled"] = True
            compiled_rules.append(prev_rule)
            reused_count += 1

    if compiled_count == 0 and reused_count == 0:
        return None

    compiled_rules.sort(key=lambda x: (x["priority"], x["id"]))
    return {
        "version": rs["version"],
        "default": dict(rs["default"]),
        "rules": compiled_rules,
    }


async def compile_ruleset(
    ruleset: dict[str, Any],
    previous: dict[str, Any] | None,
    deadline: float,
) -> dict[str, Any] | None:
    """Compile a ruleset with parallel LLM calls, cache, deadline, and previous-rule fallback."""
    precompiled = await precompile_ruleset(ruleset, deadline)
    return finalize_ruleset(ruleset, precompiled, previous)
