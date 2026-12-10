"""P3g: PS §10.2 steps 1-7, analyst verdicts, non-money events. Called only at the event's turn, under the session lock."""
import copy
import logging
from typing import Any

from app.domain.constants import (
    ACCOUNT_FROZEN,
    HOLD_CAPACITY_EXCEEDED,
    INSUFFICIENT_FUNDS,
    MONEY,
    MONEY_IN,
    PLAIN_ACK,
)
from app.engine import ledger, policy
from app.engine.evaluator import evaluate, facts_read
from app.engine.explain import explain_decision, explain_pipeline
from app.engine.facts import facts_output, make_lookup
from app.engine.timeutil import hour_key
from app.session.state import SessionState

log = logging.getLogger("nightwatch")


def _record(state: SessionState, event: dict[str, Any]) -> None:
    state.history.append(event)
    state.events_by_seq[event["seq"]] = event


def process(state: SessionState, event: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Process one validated event at its exact seq turn."""
    ev_type = event["type"]

    if ev_type not in MONEY:
        if ev_type == "ANALYST_VERDICT":
            ref_seq = event["ref_seq"]
            verdict = event["verdict"]
            ref_ev = state.events_by_seq.get(ref_seq)
            if ref_ev is not None:
                if verdict == "FRAUD":
                    if ref_ev["type"] == "TRANSFER":
                        state.confirmed_fraud.add(ref_ev["counterparty"]["account_id"])
                    ledger.release(state, ref_seq)
                elif verdict == "LEGIT":
                    ledger.capture(state, ref_seq)
        _record(state, event)
        return 200, copy.deepcopy(PLAIN_ACK)

    acct = state.accounts[event["account_id"]]

    # Step 1: Money-in always credited, even into a frozen account.
    if ev_type in MONEY_IN:
        ledger.credit(acct, event["amount"])
        _record(state, event)
        return 200, {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acct.balance,
            "facts": {},
            "explanation": explain_pipeline("APPROVE", "NONE"),
        }

    # Step 2: Account frozen.
    if acct.frozen:
        _record(state, event)
        return 200, {
            "decision": "DECLINE",
            "reason_codes": [ACCOUNT_FROZEN],
            "matched_rules": [],
            "actions": [],
            "balance_after": acct.balance,
            "facts": {},
            "explanation": explain_pipeline("DECLINE", ACCOUNT_FROZEN),
        }

    # Step 3: Insufficient funds.
    amount = event["amount"]
    if ledger.available(acct) < amount:
        _record(state, event)
        return 200, {
            "decision": "DECLINE",
            "reason_codes": [INSUFFICIENT_FUNDS],
            "matched_rules": [],
            "actions": [],
            "balance_after": acct.balance,
            "facts": {},
            "explanation": explain_pipeline("DECLINE", INSUFFICIENT_FUNDS),
        }

    # Step 4: Rule engine.
    pre_balance = ledger.available(acct)
    matched: list[dict[str, Any]] = []
    facts_dict: dict[str, Any] = {}
    decision = state.default["decision"]
    reason_codes = [state.default["reason"]]
    matched_ids: list[str] = []

    if state.ruleset is not None:
        try:
            lookup = make_lookup(state, event, pre_balance)
            matched = evaluate(state.ruleset, lookup)
            facts_dict = facts_output(facts_read(state.ruleset), lookup)
            decision, reason_codes = policy.combine(matched, state.default)
            matched_ids = [r["id"] for r in matched]
        except Exception:
            log.exception("rule evaluation failed session=%s seq=%s", state.session_id, event["seq"])
            matched = []
            facts_dict = {}
            decision = state.default["decision"]
            reason_codes = [state.default["reason"]]
            matched_ids = []

    # Step 5: HOLD capacity per Dhaka date+hour.
    if decision == "HOLD":
        hk = hour_key(event["ts"])
        used = state.hold_used.get(hk, 0)
        if used >= state.hold_cap:
            decision = "APPROVE"
            reason_codes = [HOLD_CAPACITY_EXCEEDED]
        else:
            state.hold_used[hk] = used + 1

    # Step 6: Freeze on final DECLINE if any matched DECLINE rule requests freeze.
    actions: list[dict[str, str]] = []
    if decision == "DECLINE" and any(
        r["then"]["decision"] == "DECLINE" and r["then"].get("freeze") for r in matched
    ):
        acct.frozen = True
        actions = [{"type": "FREEZE", "account_id": acct.account_id}]

    # Step 7: Apply money effect.
    internal_to = (
        event["counterparty"]["account_id"]
        if (ev_type == "TRANSFER" and event["rail"] == "INTERNAL")
        else None
    )
    if decision == "APPROVE":
        ledger.debit(acct, amount)
        if internal_to is not None:
            ledger.credit(state.accounts[internal_to], amount)
    elif decision == "HOLD":
        ledger.reserve(state, event["seq"], acct, amount, internal_to=internal_to)

    _record(state, event)
    return 200, {
        "decision": decision,
        "reason_codes": reason_codes,
        "matched_rules": matched_ids,
        "actions": actions,
        "balance_after": acct.balance,
        "facts": facts_dict,
        "explanation": explain_decision(decision, matched_ids, reason_codes, facts_dict),
    }
