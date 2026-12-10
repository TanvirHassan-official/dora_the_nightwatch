"""P2: per-session ordering, buffering, gap timeout, duplicate replay, PAYLOAD_MISMATCH, STALE_SEQ."""
import asyncio
import copy
import hashlib
import json
import logging
import time
from typing import Any, Awaitable, Callable

from app import config
from app.domain.constants import MONEY, PAYLOAD_MISMATCH, PLAIN_ACK, STALE_SEQ
from app.domain.errors import ApiError
from app.session.state import Pending, SessionState, StoredResponse

log = logging.getLogger("nightwatch")

# Hooks plugged in by P3 (pipeline) and P4 (compiler). Default stubs allow P2 to run standalone.
ProcessFn = Callable[[SessionState, dict[str, Any]], tuple[int, dict[str, Any]]]
PrecompileFn = Callable[[dict[str, Any], float], Awaitable[Any]]
FinalizeFn = Callable[[dict[str, Any], Any, dict[str, Any] | None], dict[str, Any] | None]


def _default_process(state: SessionState, event: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    state.history.append(event)
    state.events_by_seq[event["seq"]] = event
    if event["type"] in MONEY:
        acct = state.accounts[event["account_id"]]
        return 200, {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": acct.balance,
            "facts": {},
            "explanation": "APPROVE by placeholder.",
        }
    return 200, copy.deepcopy(PLAIN_ACK)


_process_fn: ProcessFn = _default_process
_precompile_fn: PrecompileFn | None = None
_finalize_fn: FinalizeFn | None = None


def configure_handlers(
    process_fn: ProcessFn | None = None,
    precompile_fn: PrecompileFn | None = None,
    finalize_fn: FinalizeFn | None = None,
) -> None:
    """Register P3 pipeline and P4 compiler hooks."""
    global _process_fn, _precompile_fn, _finalize_fn
    if process_fn is not None:
        _process_fn = process_fn
    if precompile_fn is not None:
        _precompile_fn = precompile_fn
    if finalize_fn is not None:
        _finalize_fn = finalize_fn


def fingerprint(body: dict[str, Any]) -> str:
    """Canonical JSON of the body without received_at (assumption A2), sha256."""
    canonical = json.dumps(
        {k: v for k, v in body.items() if k != "received_at"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _process_at_turn(state: SessionState, pending: Pending) -> tuple[int, dict[str, Any]]:
    event = pending.event
    ev_type = event["type"]
    try:
        if ev_type in ("SESSION_START", "RULES_UPDATE"):
            ruleset_json = event["config"]["rules"] if ev_type == "SESSION_START" else event["rules"]
            if pending.compile_task is not None and _finalize_fn is not None:
                precompiled = await pending.compile_task
                previous = None if ev_type == "SESSION_START" else state.ruleset
                compiled = _finalize_fn(ruleset_json, precompiled, previous)
                if compiled is None:
                    if ev_type == "SESSION_START":
                        state.ruleset = None
                        state.default = dict(ruleset_json["default"])
                    state.history.append(event)
                    state.events_by_seq[event["seq"]] = event
                    return 422, {"error": "COMPILATION_FAILED"}
                state.ruleset = compiled
                state.default = dict(compiled["default"])
            else:
                state.default = dict(ruleset_json["default"])

        if ev_type == "SESSION_END":
            state.ended_at = time.monotonic()

        return _process_fn(state, event)
    except Exception:
        log.exception("process_at_turn failed session=%s seq=%s type=%s", state.session_id, event["seq"], ev_type)
        if ev_type in MONEY:
            saved_rules = state.ruleset
            try:
                state.ruleset = None
                return _process_fn(state, event)
            except Exception:
                acct = state.accounts.get(event.get("account_id", ""))
                bal = acct.balance if acct is not None else 0
                return 200, {
                    "decision": state.default.get("decision", "APPROVE"),
                    "reason_codes": [state.default.get("reason", "NONE")],
                    "matched_rules": [],
                    "actions": [],
                    "balance_after": bal,
                    "facts": {},
                    "explanation": "fallback response",
                }
            finally:
                state.ruleset = saved_rules
        return 200, copy.deepcopy(PLAIN_ACK)


async def _drain(state: SessionState) -> None:
    while state.next_seq in state.pending:
        seq = state.next_seq
        pending = state.pending.pop(seq)
        status, body = await _process_at_turn(state, pending)
        if status != 400:
            state.processed[seq] = StoredResponse(
                fingerprint=pending.fingerprint,
                status=status,
                body=body,
            )
        state.next_seq = seq + 1
        if not pending.future.done():
            pending.future.set_result((status, body))


def _give_up_hole(state: SessionState) -> None:
    if not state.pending or state.next_seq in state.pending:
        return
    lowest = min(state.pending)
    for s in range(state.next_seq, lowest):
        state.given_up.add(s)
    state.next_seq = lowest


async def submit(state: SessionState, event: dict[str, Any], fp: str) -> tuple[int, dict[str, Any]]:
    """Order, deduplicate, buffer, and process event at its seq turn."""
    seq = event["seq"]
    now = time.monotonic()
    hard_deadline = now + config.REQUEST_DEADLINE_S

    async with state.lock:
        if seq in state.processed:
            stored = state.processed[seq]
            if stored.fingerprint == fp:
                return stored.status, copy.deepcopy(stored.body)
            raise ApiError(PAYLOAD_MISMATCH)

        if seq in state.given_up or seq < state.next_seq:
            raise ApiError(STALE_SEQ)

        if seq in state.pending:
            existing = state.pending[seq]
            if existing.fingerprint != fp:
                raise ApiError(PAYLOAD_MISMATCH)
            fut = existing.future
        else:
            if len(state.pending) >= config.MAX_PENDING_PER_SESSION and seq != state.next_seq:
                raise ApiError(STALE_SEQ)
            fut = asyncio.get_running_loop().create_future()
            compile_task = None
            ev_type = event["type"]
            if ev_type in ("SESSION_START", "RULES_UPDATE") and _precompile_fn is not None:
                ruleset_json = event["config"]["rules"] if ev_type == "SESSION_START" else event["rules"]
                compile_task = asyncio.create_task(
                    _precompile_fn(ruleset_json, now + config.COMPILE_DEADLINE_S)
                )
            state.pending[seq] = Pending(
                event=event,
                fingerprint=fp,
                arrival_monotonic=now,
                future=fut,
                compile_task=compile_task,
            )
            await _drain(state)

        if fut.done():
            status, body = fut.result()
            return status, copy.deepcopy(body)

    while True:
        async with state.lock:
            if fut.done():
                status, body = fut.result()
                return status, copy.deepcopy(body)
            now = time.monotonic()
            if now >= hard_deadline:
                _give_up_hole(state)
                await _drain(state)
                if fut.done():
                    status, body = fut.result()
                    return status, copy.deepcopy(body)
                # Still blocked by another hole above; advance right up to our seq if needed.
                for s in range(state.next_seq, seq):
                    state.given_up.add(s)
                state.next_seq = seq
                await _drain(state)
                status, body = fut.result()
                return status, copy.deepcopy(body)

            earliest = min(p.arrival_monotonic for p in state.pending.values())
            gap_deadline = earliest + state.gap_timeout_s
            wait_until = min(gap_deadline, hard_deadline)
            timeout = max(0.0, wait_until - now)

        try:
            await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
        except asyncio.TimeoutError:
            async with state.lock:
                if fut.done():
                    status, body = fut.result()
                    return status, copy.deepcopy(body)
                if state.pending and state.next_seq not in state.pending:
                    now = time.monotonic()
                    earliest = min(p.arrival_monotonic for p in state.pending.values())
                    if now >= earliest + state.gap_timeout_s or now >= hard_deadline:
                        _give_up_hole(state)
                        await _drain(state)
                if fut.done():
                    status, body = fut.result()
                    return status, copy.deepcopy(body)
