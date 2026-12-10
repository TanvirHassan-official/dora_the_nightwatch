from app.engine.evaluator import MISSING
from app.engine.facts import make_lookup
from app.engine.features import compute_feature
from app.session.state import Account, SessionState
from tests.fixtures.events import make_event


def _state(history=None) -> SessionState:
    return SessionState(
        session_id="S-feat",
        config={},
        gap_timeout_s=1.5,
        hold_cap=5,
        accounts={"A-113": Account("A-113", "C-113", 80000)},
        default={"decision": "APPROVE", "reason": "NONE"},
        history=history or [],
    )


def test_window_inclusive_boundaries():
    hist = [
        make_event("TRANSFER", seq=2, ts="2026-12-10T23:09:59+06:00", amount=100),  # 10m1s before -> out
        make_event("TRANSFER", seq=3, ts="2026-12-10T23:10:00+06:00", amount=200),  # exact 10m -> in
        make_event("BILL_PAY", seq=4, ts="2026-12-10T23:20:00+06:00", amount=300),  # exact 0m -> in
    ]
    cur = make_event("TRANSFER", seq=5, ts="2026-12-10T23:20:00+06:00", amount=400)
    assert compute_feature("f.out_count_10m", hist, cur) == 2
    assert compute_feature("f.out_sum_15m", hist, cur) == 600


def test_inc_vs_non_inc_features():
    hist = [make_event("TRANSFER", seq=2, ts="2026-12-10T23:15:00+06:00", amount=1000)]
    cur = make_event("TRANSFER", seq=3, ts="2026-12-10T23:20:00+06:00", amount=2500)
    assert compute_feature("f.out_sum_30m", hist, cur) == 1000
    assert compute_feature("f.out_sum_30m_inc", hist, cur) == 3500

    # Current event counts in f.senders_15m even if history is empty
    assert compute_feature("f.senders_15m", [], cur) == 1
    assert compute_feature("f.payers_60m", [], cur) == 0


def test_distinct_strict_types():
    e1 = make_event("MFS_CASHOUT", seq=2, ts="2026-12-10T23:10:00+06:00", agent_id=1)
    e2 = make_event("MFS_CASHOUT", seq=3, ts="2026-12-10T23:11:00+06:00", agent_id=True)
    e3 = make_event("MFS_CASHOUT", seq=4, ts="2026-12-10T23:12:00+06:00", agent_id="1")
    cur = make_event("MFS_CASHOUT", seq=5, ts="2026-12-10T23:20:00+06:00", agent_id="1")
    assert compute_feature("f.agents_90m", [e1, e2, e3], cur) == 3


def test_last_memo_null_does_not_fall_back():
    t1 = make_event("TRANSFER", seq=2, ts="2026-12-10T23:00:00+06:00", memo="old memo")
    t2 = make_event("TRANSFER", seq=3, ts="2026-12-10T23:05:00+06:00", memo=None)
    cur = make_event("TRANSFER", seq=4, ts="2026-12-10T23:10:00+06:00")
    assert compute_feature("f.last_memo", [t1, t2], cur) is MISSING
    assert compute_feature("f.last_memo", [t1], cur) == "old memo"


def test_missing_key_on_current_event_and_rules_update_history():
    t1 = make_event("TRANSFER", seq=2, ts="2026-12-10T23:00:00+06:00", amount=20000)
    mfs = make_event("MFS_CASHOUT", seq=3, ts="2026-12-10T23:10:00+06:00")
    assert compute_feature("f.dev_big_60m", [t1], mfs) is MISSING
    assert compute_feature("f.dev_big_60m", [t1], t1) == 1

    hist = [
        make_event("LOGIN", seq=2, ts="2026-12-10T22:40:00+06:00", success=False),
        make_event("RULES_UPDATE", seq=3, ts="2026-12-10T23:00:00+06:00"),
        make_event("LOGIN", seq=4, ts="2026-12-10T23:05:00+06:00", success=False),
    ]
    cur = make_event("TRANSFER", seq=5, ts="2026-12-10T23:20:00+06:00")
    assert compute_feature("f.failed_logins_45m", hist, cur) == 2


def test_mins_since_floors():
    sim = make_event("SIM_SWAP", seq=2, ts="2026-12-10T22:00:01+06:00")
    cur = make_event("TRANSFER", seq=3, ts="2026-12-10T23:00:00+06:00")
    assert compute_feature("f.mins_since_sim_swap", [sim], cur) == 59


def test_builtins_and_event_paths():
    ben = make_event("BENEFICIARY_ADD", seq=2, ts="2026-12-10T23:00:00+06:00")
    st = _state([ben])
    st.confirmed_fraud.add("X-771")
    tr = make_event("TRANSFER", seq=3, ts="2026-12-10T23:15:30+06:00", amount=15000, geo="Dhaka")
    tr["counterparty"]["first_seen"] = "2026-12-01"
    lookup = make_lookup(st, tr, pre_balance=80000)

    assert lookup("account.balance") == 80000
    assert lookup("txn.hour") == 23
    assert lookup("txn.geo_is_home") is False
    assert lookup("txn.amount_pct_of_monthly_avg") == 50
    assert lookup("counterparty.is_new") is False
    assert lookup("counterparty.first_seen_days") == 9
    assert lookup("counterparty.confirmed_fraud") is True
    assert lookup("counterparty.mins_since_beneficiary_add") == 15
    assert lookup("event.amount") == 15000
    assert lookup("event.memo") == "invest bonus"
    assert lookup("event.nonexistent") is MISSING

    bill = make_event("BILL_PAY", seq=4, ts="2026-12-10T23:20:00+06:00")
    lookup_bill = make_lookup(st, bill, pre_balance=50000)
    assert lookup_bill("txn.geo_is_home") is MISSING
    assert lookup_bill("counterparty.is_new") is MISSING
