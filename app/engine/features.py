"""P3d: table-driven f.* features (docs/REQUIREMENTS.md R9). One generic aggregate, no 40 hand-written functions."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from app.domain.constants import MONEY_OUT
from app.engine.evaluator import MISSING
from app.engine.timeutil import mins_between, parse_ts

OUT = MONEY_OUT


def get_path(obj: Any, path: str) -> Any:
    """Walk dotted path inside dict; return MISSING if absent or None."""
    cur = obj
    for part in path.split("."):
        if type(cur) is not dict or part not in cur:
            return MISSING
        cur = cur[part]
        if cur is None:
            return MISSING
    return cur


@dataclass(frozen=True)
class FeatureSpec:
    agg: str  # count | sum | max | distinct | last_field | mins_since
    types: frozenset[str]
    key: str
    window: int | None
    inc: bool
    filt: Callable[[dict[str, Any]], bool] | None = None
    field: str | None = None


def _build_features() -> dict[str, FeatureSpec]:
    specs: dict[str, FeatureSpec] = {
        "f.agents_90m": FeatureSpec("distinct", frozenset({"MFS_CASHOUT"}), "account_id", 90, True, field="agent_id"),
        "f.bills_20m": FeatureSpec("count", frozenset({"BILL_PAY"}), "account_id", 20, False),
        "f.card_30m": FeatureSpec("count", frozenset({"CARD_TXN"}), "card_id", 30, False),
        "f.card_cnt_5m": FeatureSpec("count", frozenset({"CARD_TXN"}), "card_id", 5, False),
        "f.card_count_10m": FeatureSpec("count", frozenset({"CARD_TXN"}), "card_id", 10, False),
        "f.card_max_120m": FeatureSpec("max", frozenset({"CARD_TXN"}), "card_id", 120, True, field="amount"),
        "f.card_max_30m": FeatureSpec("max", frozenset({"CARD_TXN"}), "card_id", 30, False, field="amount"),
        "f.card_txn_15m": FeatureSpec("count", frozenset({"CARD_TXN"}), "card_id", 15, False),
        "f.cash_count_60m": FeatureSpec("count", frozenset({"MFS_CASHOUT"}), "customer.id", 60, False),
        "f.cash_max_45m": FeatureSpec("max", frozenset({"MFS_CASHOUT"}), "account_id", 45, False, field="amount"),
        "f.cashouts_10m": FeatureSpec("count", frozenset({"MFS_CASHOUT"}), "account_id", 10, False),
        "f.cp_senders_30m": FeatureSpec("distinct", frozenset({"TRANSFER"}), "counterparty.account_id", 30, True, field="account_id"),
        "f.cust_amt_60m": FeatureSpec("sum", frozenset({"TRANSFER", "LOGIN"}), "customer.id", 60, False, field="amount"),
        "f.dev_big_60m": FeatureSpec(
            "count",
            frozenset({"TRANSFER", "MFS_CASHOUT"}),
            "device_id",
            60,
            False,
            filt=lambda e: type(e.get("amount")) is int and e["amount"] >= 10000,
        ),
        "f.dev_fail_30m": FeatureSpec(
            "count",
            frozenset({"LOGIN"}),
            "device_id",
            30,
            False,
            filt=lambda e: e.get("success") is False,
        ),
        "f.dev_people_60m": FeatureSpec("distinct", frozenset({"LOGIN", "TRANSFER"}), "device_id", 60, False, field="customer.id"),
        "f.devices_60m": FeatureSpec("distinct", frozenset({"LOGIN"}), "customer.id", 60, False, field="device_id"),
        "f.failed_25m": FeatureSpec(
            "count",
            frozenset({"LOGIN"}),
            "customer.id",
            25,
            False,
            filt=lambda e: e.get("success") is False,
        ),
        "f.last_memo": FeatureSpec("last_field", frozenset({"TRANSFER"}), "account_id", None, False, field="memo"),
        "f.last_out_memo": FeatureSpec("last_field", frozenset({"TRANSFER", "MFS_CASHOUT"}), "account_id", None, False, field="memo"),
        "f.last_reset_method": FeatureSpec("last_field", frozenset({"PASSWORD_RESET"}), "customer.id", None, False, field="method"),
        "f.mins_since_device_change": FeatureSpec("mins_since", frozenset({"DEVICE_CHANGE"}), "customer.id", None, False),
        "f.mins_since_fail": FeatureSpec(
            "mins_since",
            frozenset({"LOGIN"}),
            "customer.id",
            None,
            False,
            filt=lambda e: e.get("success") is False,
        ),
        "f.mins_since_login": FeatureSpec(
            "mins_since",
            frozenset({"LOGIN"}),
            "customer.id",
            None,
            False,
            filt=lambda e: e.get("success") is True,
        ),
        "f.mins_since_out": FeatureSpec("mins_since", OUT, "account_id", None, False),
        "f.mins_since_reset": FeatureSpec("mins_since", frozenset({"PASSWORD_RESET"}), "customer.id", None, False),
        "f.mins_since_sim_swap": FeatureSpec("mins_since", frozenset({"SIM_SWAP"}), "customer.id", None, False),
        "f.new_device": FeatureSpec("last_field", frozenset({"DEVICE_CHANGE"}), "customer.id", None, False, field="new_device_id"),
        "f.out_cnt_60m": FeatureSpec("count", OUT, "account_id", 60, False),
        "f.out_new_sum_90m": FeatureSpec(
            "sum",
            frozenset({"TRANSFER"}),
            "account_id",
            90,
            False,
            filt=lambda e: get_path(e, "counterparty.first_seen") is MISSING,
            field="amount",
        ),
        "f.out_sum_30m_inc": FeatureSpec("sum", OUT, "account_id", 30, True, field="amount"),
        "f.payers_60m": FeatureSpec("distinct", frozenset({"TRANSFER"}), "counterparty.account_id", 60, False, field="account_id"),
        "f.senders_15m": FeatureSpec("distinct", frozenset({"TRANSFER"}), "counterparty.account_id", 15, True, field="account_id"),
        "f.senders_to_cp_60m": FeatureSpec("distinct", frozenset({"TRANSFER"}), "counterparty.account_id", 60, True, field="account_id"),
        "f.small_card_10m": FeatureSpec(
            "count",
            frozenset({"CARD_TXN"}),
            "card_id",
            10,
            False,
            filt=lambda e: type(e.get("amount")) is int and e["amount"] <= 100,
        ),
        "f.tr_max_60m": FeatureSpec("max", frozenset({"TRANSFER"}), "account_id", 60, False, field="amount"),
    }

    for n in (20, 30, 45, 60):
        specs[f"f.failed_logins_{n}m"] = FeatureSpec(
            "count",
            frozenset({"LOGIN"}),
            "customer.id",
            n,
            False,
            filt=lambda e: e.get("success") is False,
        )
    for n in (10, 15, 20, 25, 30):
        specs[f"f.out_count_{n}m"] = FeatureSpec("count", OUT, "account_id", n, False)
    for n in (15, 30, 60, 90):
        specs[f"f.out_sum_{n}m"] = FeatureSpec("sum", OUT, "account_id", n, False, field="amount")
    return specs


FEATURES: dict[str, FeatureSpec] = _build_features()


def compute_feature(name: str, history: list[dict[str, Any]], event: dict[str, Any]) -> Any:
    """Compute a single f.* feature over history (and current event if spec.inc)."""
    spec = FEATURES.get(name)
    if spec is None:
        return MISSING

    cur_key = get_path(event, spec.key)
    if cur_key is MISSING:
        return MISSING

    t_now = parse_ts(event["ts"])
    t_min = None if spec.window is None else t_now - timedelta(minutes=spec.window)

    def _qualifies(ev: dict[str, Any]) -> bool:
        if ev["type"] not in spec.types:
            return False
        ev_key = get_path(ev, spec.key)
        if ev_key is MISSING or type(ev_key) is not type(cur_key) or ev_key != cur_key:
            return False
        if t_min is not None:
            t_ev = parse_ts(ev["ts"])
            if t_ev < t_min or t_ev > t_now:
                return False
        if spec.filt is not None and not spec.filt(ev):
            return False
        return True

    candidates = [ev for ev in history if _qualifies(ev)]
    if spec.inc and _qualifies(event):
        candidates.append(event)

    if spec.agg == "count":
        return len(candidates)

    if spec.agg == "sum":
        total = 0
        for ev in candidates:
            val = get_path(ev, spec.field or "amount")
            if type(val) is int:
                total += val
        return total

    if spec.agg == "max":
        vals = [val for ev in candidates if type(val := get_path(ev, spec.field or "amount")) is int]
        return max(vals) if vals else MISSING

    if spec.agg == "distinct":
        seen: set[tuple[str, Any]] = set()
        for ev in candidates:
            val = get_path(ev, spec.field or "")
            if val is not MISSING:
                seen.add((type(val).__name__, val))
        return len(seen)

    if spec.agg == "last_field":
        if not candidates:
            return MISSING
        return get_path(candidates[-1], spec.field or "")

    if spec.agg == "mins_since":
        if not candidates:
            return MISSING
        return mins_between(candidates[-1]["ts"], event["ts"])

    return MISSING
