"""P3c: combine matched rules into (decision, reason_codes). Assumption A1 lives ONLY here."""
REASON_MODE = "all_matched"  # alternatives: "final_decision_only", "first_match"

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def combine(matched: list[dict], default: dict) -> tuple[str, list[str]]:
    """Combine matched rules according to SEVERITY and REASON_MODE."""
    if not matched:
        return default["decision"], [default["reason"]]

    if REASON_MODE == "first_match":
        then = matched[0]["then"]
        return then["decision"], [then["reason"]]

    decision = max(matched, key=lambda r: SEVERITY[r["then"]["decision"]])["then"]["decision"]

    if REASON_MODE == "final_decision_only":
        reasons = list(dict.fromkeys(r["then"]["reason"] for r in matched if r["then"]["decision"] == decision))
    else:
        reasons = list(dict.fromkeys(r["then"]["reason"] for r in matched))

    if len(reasons) > 1:
        reasons = [r for r in reasons if r != "NONE"]
    return decision, reasons
