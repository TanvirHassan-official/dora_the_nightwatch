"""P3b: strict-type condition evaluation. bool is NOT a number; missing -> False (except is_missing)."""

MISSING = object()


def evaluate(ruleset: dict, lookup) -> list[dict]:
    """Matched rules in evaluation order (priority, id), honouring enabled and stop."""
    raise NotImplementedError


def facts_read(ruleset: dict) -> list[str]:
    """Built-in facts and features read by ALL enabled rules (ignore stop), no event.*, first-appearance order."""
    raise NotImplementedError
