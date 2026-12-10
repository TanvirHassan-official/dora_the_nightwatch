"""P3b: strict-type condition evaluation. bool is NOT a number; missing -> False (except is_missing)."""
from collections.abc import Callable
from typing import Any
import unicodedata

MISSING = object()
_MAX_DEPTH = 10


def is_num(x: Any) -> bool:
    """True only for plain ints (excludes bool and float)."""
    return type(x) is int


def _nfc_lower(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def eval_leaf(fact_val: Any, op: str, value: Any) -> bool:
    """Evaluate a single leaf condition with strict JSON type semantics."""
    if op == "is_missing":
        return fact_val is MISSING or fact_val is None
    if fact_val is MISSING or fact_val is None:
        return False

    if op == "eq":
        return type(fact_val) is type(value) and fact_val == value
    if op == "neq":
        return type(fact_val) is type(value) and fact_val != value

    if op in ("gt", "gte", "lt", "lte"):
        if not (is_num(fact_val) and is_num(value)):
            return False
        if op == "gt":
            return fact_val > value
        if op == "gte":
            return fact_val >= value
        if op == "lt":
            return fact_val < value
        return fact_val <= value

    if op in ("in", "not_in"):
        if type(value) is not list:
            return False
        matched = any(type(e) is type(fact_val) and e == fact_val for e in value)
        return matched if op == "in" else not matched

    if op == "contains_any":
        if type(fact_val) is not str or type(value) is not list:
            return False
        hay = _nfc_lower(fact_val)
        return any(type(e) is str and _nfc_lower(e) in hay for e in value)

    return False


def eval_cond(node: Any, lookup: Callable[[str], Any], depth: int = 0) -> bool:
    """Recursively evaluate a condition AST node."""
    if depth > _MAX_DEPTH or type(node) is not dict:
        return False
    if "all" in node:
        children = node["all"]
        return type(children) is list and all(eval_cond(c, lookup, depth + 1) for c in children)
    if "any" in node:
        children = node["any"]
        return type(children) is list and any(eval_cond(c, lookup, depth + 1) for c in children)
    if "not" in node:
        return not eval_cond(node["not"], lookup, depth + 1)
    if "fact" in node and "op" in node:
        return eval_leaf(lookup(node["fact"]), node["op"], node.get("value"))
    return False


def evaluate(ruleset: dict, lookup: Callable[[str], Any]) -> list[dict]:
    """Matched rules in evaluation order (priority, id), honouring enabled and stop."""
    rules = sorted(
        (r for r in ruleset.get("rules", []) if r.get("enabled") is True),
        key=lambda r: (r["priority"], r["id"]),
    )
    matched: list[dict] = []
    for rule in rules:
        if eval_cond(rule["when"], lookup):
            matched.append(rule)
            if rule.get("stop"):
                break
    return matched


def _walk_facts(node: Any, out: list[str], seen: set[str], known: frozenset[str], depth: int = 0) -> None:
    if depth > _MAX_DEPTH or type(node) is not dict:
        return
    if "all" in node and type(node["all"]) is list:
        for child in node["all"]:
            _walk_facts(child, out, seen, known, depth + 1)
    elif "any" in node and type(node["any"]) is list:
        for child in node["any"]:
            _walk_facts(child, out, seen, known, depth + 1)
    elif "not" in node:
        _walk_facts(node["not"], out, seen, known, depth + 1)
    elif "fact" in node:
        name = node["fact"]
        if (
            type(name) is str
            and not name.startswith("event.")
            and name in known
            and name not in seen
        ):
            seen.add(name)
            out.append(name)


def facts_read(ruleset: dict, known: frozenset[str] | None = None) -> list[str]:
    """Built-in facts and features read by ALL enabled rules (ignore stop), no event.*, first-appearance order."""
    if known is None:
        from app.engine.facts import KNOWN_NON_EVENT_FACTS

        known = KNOWN_NON_EVENT_FACTS

    rules = sorted(
        (r for r in ruleset.get("rules", []) if r.get("enabled") is True),
        key=lambda r: (r["priority"], r["id"]),
    )
    out: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        _walk_facts(rule.get("when"), out, seen, known)
    return out
