"""P1: validate(body) -> dict or raise ApiError(400, ...). See docs/phases/P1-validation.md."""
from app.domain.constants import EVENT_TYPES, INVALID_FIELD, MISSING_FIELD, UNKNOWN_TYPE
from app.domain.errors import ApiError
from app.validation.schemas import ENVELOPE_SPEC, FIELDS, check_struct


def validate(body: dict) -> dict:
    """Validate incoming event dict against envelope and per-type schema."""
    if "type" not in body or body["type"] is None:
        raise ApiError(MISSING_FIELD)
    ev_type = body["type"]
    if type(ev_type) is not str:
        raise ApiError(INVALID_FIELD)
    if ev_type not in EVENT_TYPES:
        raise ApiError(UNKNOWN_TYPE)

    check_struct(body, ENVELOPE_SPEC)
    check_struct(body, FIELDS[ev_type])
    return body
