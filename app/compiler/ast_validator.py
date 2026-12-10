"""P4d: closed-grammar validation of model output. Unknown facts become unknown.* (missing), never a failure."""
import re
from typing import Any

from app.compiler.registry import is_known
from app.domain.constants import DECISIONS, FRAUD_REASONS, OPERATORS

_FACT_RE = re.compile(r"^[a-z_]+(\.[A-Za-z0-9_]+)+\Z")
_SAFE_FACT_RE = re.compile(r"^[A-Za-z0-9_.-]+\Z")
_MAX_DEPTH = 6
_MAX_NODES = 200


class CompileError(Exception):
    """Raised when LLM output fails AST grammar validation."""


def _is_scalar(v: Any) -> bool:
    return v is None or type(v) in (str, int, bool)


def _normalize_fact(fact: Any) -> str:
    if type(fact) is not str or not fact:
        raise CompileError("fact must be a non-empty string")
    if is_known(fact):
        return fact
    if fact.startswith("unknown.") and _FACT_RE.match(fact):
        return fact
    if not _SAFE_FACT_RE.match(fact):
        raise CompileError(f"invalid fact name: {fact!r}")
    return f"unknown.{fact}"


def _validate_cond(node: Any, depth: int, counter: list[int]) -> dict[str, Any]:
    if depth > _MAX_DEPTH:
        raise CompileError(f"condition nesting exceeds {_MAX_DEPTH}")
    counter[0] += 1
    if counter[0] > _MAX_NODES:
        raise CompileError(f"condition nodes exceed {_MAX_NODES}")
    if type(node) is not dict:
        raise CompileError("condition node must be object")

    keys = set(node.keys())
    if keys == {"all"}:
        children = node["all"]
        if type(children) is not list:
            raise CompileError("'all' must be a list")
        return {"all": [_validate_cond(c, depth + 1, counter) for c in children]}

    if keys == {"any"}:
        children = node["any"]
        if type(children) is not list:
            raise CompileError("'any' must be a list")
        return {"any": [_validate_cond(c, depth + 1, counter) for c in children]}

    if keys == {"not"}:
        return {"not": _validate_cond(node["not"], depth + 1, counter)}

    if "fact" in keys and "op" in keys and keys <= {"fact", "op", "value"}:
        fact = _normalize_fact(node["fact"])
        op = node["op"]
        if type(op) is not str or op not in OPERATORS:
            raise CompileError(f"invalid operator: {op!r}")

        if op == "is_missing":
            return {"fact": fact, "op": "is_missing", "value": None}

        if "value" not in node:
            raise CompileError(f"operator {op} requires 'value'")
        val = node["value"]

        if op in ("gt", "gte", "lt", "lte"):
            if type(val) is not int:
                raise CompileError(f"operator {op} requires integer value, got {type(val).__name__}")
            return {"fact": fact, "op": op, "value": val}

        if op in ("in", "not_in"):
            if type(val) is not list or not all(_is_scalar(x) for x in val):
                raise CompileError(f"operator {op} requires list of scalars")
            return {"fact": fact, "op": op, "value": list(val)}

        if op == "contains_any":
            if type(val) is not list or not all(type(x) is str for x in val):
                raise CompileError("operator contains_any requires list of strings")
            return {"fact": fact, "op": op, "value": list(val)}

        # eq / neq
        if not _is_scalar(val):
            raise CompileError(f"operator {op} requires scalar value")
        return {"fact": fact, "op": op, "value": val}

    raise CompileError(f"unrecognized condition node keys: {sorted(keys)}")


def validate_ast(raw_obj: Any) -> dict[str, Any]:
    """Validate and normalize a single compiled rule body {when, then, stop}."""
    if type(raw_obj) is not dict:
        raise CompileError("root must be a JSON object")
    if set(raw_obj.keys()) != {"when", "then", "stop"}:
        raise CompileError(f"root keys must be when/then/stop, got {sorted(raw_obj.keys())}")

    then = raw_obj["then"]
    if type(then) is not dict:
        raise CompileError("'then' must be an object")
    if not set(then.keys()) <= {"decision", "reason", "freeze"}:
        raise CompileError(f"unexpected keys in 'then': {sorted(then.keys())}")

    decision = then.get("decision")
    reason = then.get("reason")
    if type(decision) is not str or decision not in DECISIONS:
        raise CompileError(f"invalid decision: {decision!r}")
    if type(reason) is not str or reason not in FRAUD_REASONS:
        raise CompileError(f"invalid reason: {reason!r}")

    freeze = then.get("freeze", False)
    if type(freeze) is not bool:
        raise CompileError("'freeze' must be a boolean")
    if decision != "DECLINE":
        freeze = False

    stop = raw_obj["stop"]
    if type(stop) is not bool:
        raise CompileError("'stop' must be a boolean")

    when = _validate_cond(raw_obj["when"], depth=1, counter=[0])
    return {
        "when": when,
        "then": {"decision": decision, "reason": reason, "freeze": freeze},
        "stop": stop,
    }
