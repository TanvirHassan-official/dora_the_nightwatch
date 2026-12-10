"""P2: per-session ordering, buffering, gap timeout, duplicate replay, PAYLOAD_MISMATCH, STALE_SEQ."""


async def submit(state, event: dict, fingerprint: str) -> tuple[int, dict]:
    raise NotImplementedError


def fingerprint(body: dict) -> str:
    """Canonical JSON of the body without received_at (assumption A2), sha256."""
    raise NotImplementedError
