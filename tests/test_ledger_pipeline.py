from app.engine.pipeline import process
from app.session.state import Account, SessionState
from tests.fixtures.events import make_event


R1_COMPILED = {
    "version": "R-1",
    "default": {"decision": "APPROVE", "reason": "NONE"},
    "rules": [
        {
            "id": "R-ATO-02",
            "priority": 10,
            "enabled": True,
            "when": {
                "all": [
                    {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                    {"fact": "counterparty.is_new", "op": "eq", "value": True},
                    {
                        "any": [
                            {"fact": "event.amount", "op": "gte", "value": 50000},
                            {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                        ]
                    },
                ]
            },
            "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
            "stop": True,
        }
    ],
}

R2_COMPILED = {
    "version": "R-2",
    "default": {"decision": "APPROVE", "reason": "NONE"},
    "rules": [
        R1_COMPILED["rules"][0],
        {
            "id": "R-ATO-03",
            "priority": 20,
            "enabled": True,
            "when": {
                "all": [
                    {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
                    {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                ]
            },
            "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
            "stop": False,
        },
    ],
}


def _make_state(balance=80000, hold_cap=5, extra_accounts=None) -> SessionState:
    accounts = {"A-113": Account("A-113", "C-113", balance)}
    if extra_accounts:
        accounts.update(extra_accounts)
    return SessionState(
        session_id="S-014",
        config={},
        gap_timeout_s=1.5,
        hold_cap=hold_cap,
        accounts=accounts,
        default={"decision": "APPROVE", "reason": "NONE"},
    )


def test_money_in_into_frozen_account():
    st = _make_state(balance=1000)
    st.accounts["A-113"].frozen = True
    status, body = process(st, make_event("SALARY_CREDIT", seq=2, amount=5000))
    assert status == 200
    assert body["decision"] == "APPROVE"
    assert body["balance_after"] == 6000
    assert st.accounts["A-113"].balance == 6000


def test_available_balance_after_hold_and_insufficient_funds():
    st = _make_state(balance=10000)
    st.ruleset = R2_COMPILED
    process(st, make_event("LOGIN", seq=2, ts="2026-12-10T22:50:00+06:00", success=False))
    process(st, make_event("LOGIN", seq=3, ts="2026-12-10T22:55:00+06:00", success=False))
    process(st, make_event("SIM_SWAP", seq=4, ts="2026-12-10T23:00:00+06:00"))

    # Hold 7000 -> available becomes 3000
    _, b5 = process(st, make_event("TRANSFER", seq=5, ts="2026-12-10T23:05:00+06:00", amount=7000))
    assert b5["decision"] == "HOLD"
    assert b5["balance_after"] == 3000

    # Transfer 4000 -> INSUFFICIENT_FUNDS (even though opening was 10000)
    _, b6 = process(st, make_event("TRANSFER", seq=6, ts="2026-12-10T23:06:00+06:00", amount=4000))
    assert b6["decision"] == "DECLINE"
    assert b6["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert b6["balance_after"] == 3000
    assert b6["facts"] == {}


def test_hold_capacity_per_dhaka_hour_and_no_refund_on_resolve():
    st = _make_state(balance=100000, hold_cap=1)
    st.ruleset = R2_COMPILED
    process(st, make_event("LOGIN", seq=2, ts="2026-12-10T22:50:00+06:00", success=False))
    process(st, make_event("LOGIN", seq=3, ts="2026-12-10T22:55:00+06:00", success=False))
    process(st, make_event("SIM_SWAP", seq=4, ts="2026-12-10T23:00:00+06:00"))

    _, b5 = process(st, make_event("TRANSFER", seq=5, ts="2026-12-10T23:10:00+06:00", amount=1000))
    assert b5["decision"] == "HOLD"

    # Resolve seq 5 -> capacity for hour 23 is still consumed!
    process(st, make_event("ANALYST_VERDICT", seq=6, ts="2026-12-10T23:11:00+06:00", ref_seq=5, verdict="FRAUD"))
    assert st.accounts["A-113"].balance == 100000

    # Next hold in same hour 23 (11 mins later so f.out_count_10m == 0) -> APPROVE with HOLD_CAPACITY_EXCEEDED
    _, b7 = process(st, make_event("TRANSFER", seq=7, ts="2026-12-10T23:21:00+06:00", amount=2000))
    assert b7["decision"] == "APPROVE"
    assert b7["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert b7["matched_rules"] == ["R-ATO-03"]
    assert b7["balance_after"] == 98000

    # Next hour 00 on next day -> capacity resets!
    process(st, make_event("LOGIN", seq=8, ts="2026-12-10T23:50:00+06:00", success=False))
    process(st, make_event("LOGIN", seq=9, ts="2026-12-10T23:55:00+06:00", success=False))
    process(st, make_event("SIM_SWAP", seq=10, ts="2026-12-11T00:00:00+06:00"))
    _, b11 = process(st, make_event("TRANSFER", seq=11, ts="2026-12-11T00:05:00+06:00", amount=1000))
    assert b11["decision"] == "HOLD"


def test_freeze_only_on_decline_freeze_and_later_frozen():
    st = _make_state(balance=100000)
    st.ruleset = R2_COMPILED
    process(st, make_event("SIM_SWAP", seq=2, ts="2026-12-10T23:00:00+06:00"))

    _, b3 = process(st, make_event("TRANSFER", seq=3, ts="2026-12-10T23:10:00+06:00", amount=50000))
    assert b3["decision"] == "DECLINE"
    assert b3["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert b3["matched_rules"] == ["R-ATO-02"]
    assert b3["actions"] == [{"type": "FREEZE", "account_id": "A-113"}]
    assert b3["balance_after"] == 100000
    assert set(b3["facts"].keys()) == {
        "f.mins_since_sim_swap",
        "counterparty.is_new",
        "f.out_count_10m",
        "f.failed_logins_45m",
    }

    _, b4 = process(st, make_event("BILL_PAY", seq=4, ts="2026-12-10T23:12:00+06:00", amount=500))
    assert b4["decision"] == "DECLINE"
    assert b4["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert b4["actions"] == []


def test_internal_transfer_and_analyst_verdict_edges():
    st = _make_state(
        balance=50000,
        extra_accounts={"A-200": Account("A-200", "C-200", 1000)},
    )
    # 1. Approved INTERNAL -> receiver credited immediately
    tr_ok = make_event("TRANSFER", seq=2, ts="2026-12-10T22:35:00+06:00", amount=5000, rail="INTERNAL")
    tr_ok["counterparty"]["account_id"] = "A-200"
    _, b2 = process(st, tr_ok)
    assert b2["decision"] == "APPROVE"
    assert st.accounts["A-113"].balance == 45000
    assert st.accounts["A-200"].balance == 6000

    # 2. Held INTERNAL + LEGIT -> receiver credited on capture
    st.ruleset = R2_COMPILED
    process(st, make_event("LOGIN", seq=3, ts="2026-12-10T22:50:00+06:00", success=False))
    process(st, make_event("LOGIN", seq=4, ts="2026-12-10T22:55:00+06:00", success=False))
    process(st, make_event("SIM_SWAP", seq=5, ts="2026-12-10T23:00:00+06:00"))
    tr_hold1 = make_event("TRANSFER", seq=6, ts="2026-12-10T23:05:00+06:00", amount=4000, rail="INTERNAL")
    tr_hold1["counterparty"]["account_id"] = "A-200"
    _, b6 = process(st, tr_hold1)
    assert b6["decision"] == "HOLD"
    assert st.accounts["A-113"].balance == 41000
    assert st.accounts["A-200"].balance == 6000  # not credited yet

    process(st, make_event("ANALYST_VERDICT", seq=7, ts="2026-12-10T23:06:00+06:00", ref_seq=6, verdict="LEGIT"))
    assert st.accounts["A-113"].balance == 41000
    assert st.accounts["A-200"].balance == 10000

    # Repeat verdict -> no effect
    process(st, make_event("ANALYST_VERDICT", seq=8, ts="2026-12-10T23:07:00+06:00", ref_seq=6, verdict="FRAUD"))
    assert st.accounts["A-113"].balance == 41000
    assert st.accounts["A-200"].balance == 10000

    # 3. Held INTERNAL + FRAUD -> sender released, receiver not credited, confirmed_fraud marked
    tr_hold2 = make_event("TRANSFER", seq=9, ts="2026-12-10T23:16:00+06:00", amount=3000, rail="INTERNAL")
    tr_hold2["counterparty"]["account_id"] = "A-200"
    process(st, tr_hold2)
    assert st.accounts["A-113"].balance == 38000
    process(st, make_event("ANALYST_VERDICT", seq=10, ts="2026-12-10T23:17:00+06:00", ref_seq=9, verdict="FRAUD"))
    assert st.accounts["A-113"].balance == 41000
    assert st.accounts["A-200"].balance == 10000
    assert "A-200" in st.confirmed_fraud

    # 4. Verdict on unknown or future seq -> no effect
    process(st, make_event("ANALYST_VERDICT", seq=11, ts="2026-12-10T23:18:00+06:00", ref_seq=999, verdict="FRAUD"))

    # 5. FRAUD verdict on a declined TRANSFER still marks counterparty confirmed_fraud
    tr_declined = make_event("TRANSFER", seq=12, ts="2026-12-10T23:19:00+06:00", amount=999999)
    tr_declined["counterparty"]["account_id"] = "X-FRAUD"
    _, b12 = process(st, tr_declined)
    assert b12["decision"] == "DECLINE"
    process(st, make_event("ANALYST_VERDICT", seq=13, ts="2026-12-10T23:20:00+06:00", ref_seq=12, verdict="FRAUD"))
    assert "X-FRAUD" in st.confirmed_fraud


def test_night0_golden_pipeline(night0):
    deliveries = {d["event"]["seq"]: d for d in night0["deliveries"]}
    start_ev = deliveries[1]["event"]
    cfg = start_ev["config"]
    st = SessionState(
        session_id=start_ev["session_id"],
        config=cfg,
        gap_timeout_s=cfg["gap_timeout_ms"] / 1000.0,
        hold_cap=cfg["hold_capacity_per_hour"],
        accounts={
            a["account_id"]: Account(a["account_id"], a["customer_id"], a["balance"])
            for a in cfg["accounts"]
        },
        default=dict(cfg["rules"]["default"]),
        ruleset=R1_COMPILED,
    )
    for seq in range(1, 8):
        ev = deliveries[seq]["event"]
        if ev["type"] == "RULES_UPDATE":
            st.ruleset = R2_COMPILED
            st.default = dict(R2_COMPILED["default"])
        status, body = process(st, ev)
        assert status == deliveries[seq]["status"]
        assert body == deliveries[seq]["body"]
