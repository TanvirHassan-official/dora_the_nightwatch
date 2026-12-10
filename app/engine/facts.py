"""P3e: built-in facts (R8), event.<path> lookup, facts output builder."""
from collections.abc import Callable
from typing import Any

from app.domain.constants import MONEY_OUT
from app.engine.evaluator import MISSING
from app.engine.features import FEATURES, compute_feature, get_path
from app.engine.timeutil import day_diff, dhaka_hour, mins_between

BUILTIN_FACTS = frozenset({
    "account.balance",
    "txn.hour",
    "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new",
    "counterparty.first_seen_days",
    "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
})

KNOWN_NON_EVENT_FACTS = BUILTIN_FACTS | frozenset(FEATURES.keys())


def _compute_builtin(name: str, state: Any, event: dict[str, Any], pre_balance: int) -> Any:
    ev_type = event["type"]
    if ev_type not in MONEY_OUT:
        return MISSING

    if name == "account.balance":
        return pre_balance
    if name == "txn.hour":
        return dhaka_hour(event["ts"])
    if name == "txn.geo_is_home":
        if "geo" not in event or event["geo"] is None:
            return MISSING
        return event["geo"] == event["customer"]["home_geo"]
    if name == "txn.amount_pct_of_monthly_avg":
        avg = event["customer"]["avg_monthly_out"]
        return (event["amount"] * 100) // max(1, avg)

    if ev_type != "TRANSFER":
        return MISSING

    cp = event["counterparty"]
    if name == "counterparty.is_new":
        return cp["first_seen"] is None
    if name == "counterparty.first_seen_days":
        if cp["first_seen"] is None:
            return MISSING
        return day_diff(cp["first_seen"], event["ts"])
    if name == "counterparty.confirmed_fraud":
        return cp["account_id"] in state.confirmed_fraud
    if name == "counterparty.mins_since_beneficiary_add":
        cust_id = event["customer"]["id"]
        cp_acct = cp["account_id"]
        for past in reversed(state.history):
            if (
                past["type"] == "BENEFICIARY_ADD"
                and past["customer"]["id"] == cust_id
                and past["beneficiary"]["account_id"] == cp_acct
            ):
                return mins_between(past["ts"], event["ts"])
        return MISSING
    return MISSING


def make_lookup(state: Any, event: dict[str, Any], pre_balance: int) -> Callable[[str], Any]:
    """Return a memoized fact lookup function for the current event."""
    cache: dict[str, Any] = {}

    def lookup(name: str) -> Any:
        if name in cache:
            return cache[name]
        if name.startswith("event."):
            val = get_path(event, name[6:])
        elif name in BUILTIN_FACTS:
            val = _compute_builtin(name, state, event, pre_balance)
        elif name in FEATURES:
            val = compute_feature(name, state.history, event)
        else:
            val = MISSING
        cache[name] = val
        return val

    return lookup


def facts_output(names: list[str], lookup: Callable[[str], Any]) -> dict[str, Any]:
    """Build JSON-serializable facts dict for every built-in/feature read by enabled rules."""
    out: dict[str, Any] = {}
    for name in names:
        val = lookup(name)
        out[name] = None if val is MISSING else val
    return out
