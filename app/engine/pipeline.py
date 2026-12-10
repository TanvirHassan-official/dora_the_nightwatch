"""P3g: PS §10.2 steps 1-7, analyst verdicts, non-money events. Called only at the event's turn, under the session lock."""


def process(state, event: dict) -> tuple[int, dict]:
    raise NotImplementedError
