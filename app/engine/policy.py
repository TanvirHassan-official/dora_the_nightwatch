"""P3c: combine matched rules into (decision, reason_codes). Assumption A1 lives ONLY here."""
REASON_MODE = "all_matched"  # alternatives: "final_decision_only", "first_match"


def combine(matched: list[dict], default: dict) -> tuple[str, list[str]]:
    raise NotImplementedError
