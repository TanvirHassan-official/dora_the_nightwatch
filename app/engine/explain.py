"""P3h: explanation string in the Night 0 format:
"HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: f.mins_since_sim_swap=15, counterparty.is_new=true, ..."
"""
from typing import Any


def _fmt_val(v: Any) -> str:
    if v is None:
        return "null"
    if type(v) is bool:
        return "true" if v else "false"
    return str(v)


def explain_decision(
    decision: str,
    matched_ids: list[str],
    reason_codes: list[str],
    facts: dict[str, Any],
) -> str:
    who = ", ".join(matched_ids) if matched_ids else "default"
    reasons = ", ".join(reason_codes)
    if facts:
        facts_str = ", ".join(f"{k}={_fmt_val(v)}" for k, v in facts.items())
        return f"{decision} by {who} ({reasons}); facts: {facts_str}."
    return f"{decision} by {who} ({reasons})."


def explain_pipeline(decision: str, reason: str) -> str:
    return f"{decision} by pipeline ({reason})."
