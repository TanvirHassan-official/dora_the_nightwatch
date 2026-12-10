"""P1: declarative required-field table per event type. Spec: docs/REQUIREMENTS.md R2."""
from datetime import date, datetime
import re
from typing import Any, Callable

from app.domain.constants import (
    AGE_BANDS,
    DECISIONS,
    ENTRY_MODES,
    FRAUD_REASONS,
    INVALID_FIELD,
    MISSING_FIELD,
    RAILS,
    SEGMENTS,
    VERDICTS,
)
from app.domain.errors import ApiError

_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00\Z")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")

Checker = Callable[[Any], None]


def is_str(v: Any) -> None:
    if type(v) is not str:
        raise ApiError(INVALID_FIELD)


def is_int(v: Any) -> None:
    if type(v) is not int:
        raise ApiError(INVALID_FIELD)


def pos_int(v: Any) -> None:
    if type(v) is not int or v <= 0:
        raise ApiError(INVALID_FIELD)


def nonneg_int(v: Any) -> None:
    if type(v) is not int or v < 0:
        raise ApiError(INVALID_FIELD)


def is_bool(v: Any) -> None:
    if type(v) is not bool:
        raise ApiError(INVALID_FIELD)


def is_ts(v: Any) -> None:
    if type(v) is not str or not _TS_RE.match(v):
        raise ApiError(INVALID_FIELD)
    try:
        datetime.fromisoformat(v)
    except ValueError:
        raise ApiError(INVALID_FIELD)


def is_date(v: Any) -> None:
    if type(v) is not str or not _DATE_RE.match(v):
        raise ApiError(INVALID_FIELD)
    try:
        date.fromisoformat(v)
    except ValueError:
        raise ApiError(INVALID_FIELD)


def enum_of(values: frozenset[str]) -> Checker:
    def _check(v: Any) -> None:
        if type(v) is not str or v not in values:
            raise ApiError(INVALID_FIELD)

    return _check


def check_struct(obj: Any, spec: list[tuple[str, Checker, str]]) -> None:
    """Validate dict against [(field, checker, mode)] where mode in {'req', 'opt', 'nullable_key'}."""
    if type(obj) is not dict:
        raise ApiError(INVALID_FIELD)
    # Presence pass first, then value pass (so missing fields yield MISSING_FIELD before INVALID_FIELD).
    for key, _chk, mode in spec:
        if mode == "req":
            if key not in obj or obj[key] is None:
                raise ApiError(MISSING_FIELD)
        elif mode == "nullable_key":
            if key not in obj:
                raise ApiError(MISSING_FIELD)
    for key, chk, mode in spec:
        if mode == "opt":
            if key in obj and obj[key] is not None:
                chk(obj[key])
        elif mode == "nullable_key":
            if obj[key] is not None:
                chk(obj[key])
        else:
            chk(obj[key])


def _struct(spec: list[tuple[str, Checker, str]]) -> Checker:
    def _check(v: Any) -> None:
        check_struct(v, spec)

    return _check


CUSTOMER_SPEC: list[tuple[str, Checker, str]] = [
    ("id", is_str, "req"),
    ("segment", enum_of(SEGMENTS), "req"),
    ("age_band", enum_of(AGE_BANDS), "req"),
    ("account_age_days", nonneg_int, "req"),
    ("last_active_days", nonneg_int, "req"),
    ("avg_monthly_out", nonneg_int, "req"),
    ("home_geo", is_str, "req"),
]
CUSTOMER = _struct(CUSTOMER_SPEC)

COUNTERPARTY = _struct([
    ("account_id", is_str, "req"),
    ("bank", is_str, "req"),
    ("name", is_str, "req"),
    ("first_seen", is_date, "nullable_key"),
])

MERCHANT = _struct([
    ("id", is_str, "req"),
    ("category", is_str, "req"),
    ("country", is_str, "req"),
])

BENEFICIARY = _struct([
    ("account_id", is_str, "req"),
    ("bank", is_str, "req"),
    ("name", is_str, "req"),
])

_RULE_DEFAULT = _struct([
    ("decision", enum_of(DECISIONS), "req"),
    ("reason", enum_of(FRAUD_REASONS), "req"),
])

_RULE_ITEM = _struct([
    ("id", is_str, "req"),
    ("priority", is_int, "req"),
    ("enabled", is_bool, "req"),
    ("text", is_str, "req"),
])


def _rules_list(v: Any) -> None:
    if type(v) is not list:
        raise ApiError(INVALID_FIELD)
    for item in v:
        _RULE_ITEM(item)


RULESET = _struct([
    ("version", is_str, "req"),
    ("default", _RULE_DEFAULT, "req"),
    ("rules", _rules_list, "req"),
])

_ACCOUNT_ITEM = _struct([
    ("account_id", is_str, "req"),
    ("customer_id", is_str, "req"),
    ("balance", is_int, "req"),
])


def _accounts_list(v: Any) -> None:
    if type(v) is not list or len(v) == 0:
        raise ApiError(INVALID_FIELD)
    for item in v:
        _ACCOUNT_ITEM(item)


CONFIG = _struct([
    ("night_start", is_ts, "req"),
    ("night_end", is_ts, "req"),
    ("hold_capacity_per_hour", nonneg_int, "req"),
    ("gap_timeout_ms", nonneg_int, "req"),
    ("accounts", _accounts_list, "req"),
    ("rules", RULESET, "req"),
])

ENVELOPE_SPEC: list[tuple[str, Checker, str]] = [
    ("session_id", is_str, "req"),
    ("seq", pos_int, "req"),
    ("ts", is_ts, "req"),
    ("received_at", is_ts, "req"),
]

FIELDS: dict[str, list[tuple[str, Checker, str]]] = {
    "ANALYST_VERDICT": [
        ("ref_seq", is_int, "req"),
        ("verdict", enum_of(VERDICTS), "req"),
    ],
    "BENEFICIARY_ADD": [
        ("customer", CUSTOMER, "req"),
        ("beneficiary", BENEFICIARY, "req"),
    ],
    "BILL_PAY": [
        ("customer", CUSTOMER, "req"),
        ("account_id", is_str, "req"),
        ("amount", pos_int, "req"),
        ("biller_category", is_str, "req"),
    ],
    "CARD_TXN": [
        ("customer", CUSTOMER, "req"),
        ("account_id", is_str, "req"),
        ("amount", pos_int, "req"),
        ("card_id", is_str, "req"),
        ("merchant", MERCHANT, "req"),
        ("entry_mode", enum_of(ENTRY_MODES), "req"),
    ],
    "DEVICE_CHANGE": [
        ("customer", CUSTOMER, "req"),
        ("old_device_id", is_str, "req"),
        ("new_device_id", is_str, "req"),
    ],
    "LOGIN": [
        ("customer", CUSTOMER, "req"),
        ("device_id", is_str, "req"),
        ("geo", is_str, "req"),
        ("success", is_bool, "req"),
    ],
    "MFS_CASHOUT": [
        ("customer", CUSTOMER, "req"),
        ("account_id", is_str, "req"),
        ("amount", pos_int, "req"),
        ("agent_id", is_str, "req"),
        ("geo", is_str, "req"),
        ("memo", is_str, "opt"),
    ],
    "PASSWORD_RESET": [
        ("customer", CUSTOMER, "req"),
        ("device_id", is_str, "req"),
        ("method", is_str, "req"),
    ],
    "REMITTANCE_IN": [
        ("customer", CUSTOMER, "req"),
        ("account_id", is_str, "req"),
        ("amount", pos_int, "req"),
        ("source_country", is_str, "req"),
    ],
    "RULES_UPDATE": [
        ("rules", RULESET, "req"),
    ],
    "SALARY_CREDIT": [
        ("customer", CUSTOMER, "req"),
        ("account_id", is_str, "req"),
        ("amount", pos_int, "req"),
        ("source", is_str, "req"),
    ],
    "SESSION_END": [],
    "SESSION_START": [
        ("config", CONFIG, "req"),
    ],
    "SIM_SWAP": [
        ("customer", CUSTOMER, "req"),
    ],
    "TRANSFER": [
        ("customer", CUSTOMER, "req"),
        ("account_id", is_str, "req"),
        ("amount", pos_int, "req"),
        ("rail", enum_of(RAILS), "req"),
        ("device_id", is_str, "req"),
        ("geo", is_str, "req"),
        ("counterparty", COUNTERPARTY, "req"),
        ("memo", is_str, "opt"),
    ],
}
