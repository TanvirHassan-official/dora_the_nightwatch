"""P2: SessionStore (create on SESSION_START, UNKNOWN_SESSION/UNKNOWN_ACCOUNT checks, TTL eviction, caps)."""
import time

from app import config
from app.domain.constants import INVALID_FIELD, MONEY, UNKNOWN_ACCOUNT, UNKNOWN_SESSION
from app.domain.errors import ApiError
from app.session.state import Account, SessionState


class SessionStore:
    """In-memory store of active night sessions."""

    def __init__(self) -> None:
        self.sessions: dict[str, SessionState] = {}

    def create_or_get_for_start(self, event: dict) -> SessionState:
        """Create a SessionState on seq=1 SESSION_START, or return existing for duplicate/mismatch handling."""
        if event["seq"] != 1:
            raise ApiError(INVALID_FIELD)
        sid = event["session_id"]
        now = time.monotonic()
        existing = self.sessions.get(sid)
        if existing is not None:
            existing.last_touch = now
            return existing

        if len(self.sessions) >= config.MAX_SESSIONS:
            self.evict_expired(now)
        if len(self.sessions) >= config.MAX_SESSIONS:
            oldest_sid = min(self.sessions, key=lambda k: self.sessions[k].last_touch)
            del self.sessions[oldest_sid]

        cfg = event["config"]
        accounts = {
            a["account_id"]: Account(
                account_id=a["account_id"],
                customer_id=a["customer_id"],
                balance=a["balance"],
            )
            for a in cfg["accounts"]
        }
        state = SessionState(
            session_id=sid,
            config=cfg,
            gap_timeout_s=cfg["gap_timeout_ms"] / 1000.0,
            hold_cap=cfg["hold_capacity_per_hour"],
            accounts=accounts,
            default=dict(cfg["rules"]["default"]),
            last_touch=now,
        )
        self.sessions[sid] = state
        return state

    def get_and_check(self, event: dict) -> SessionState:
        """Look up existing session and verify money event account_ids."""
        sid = event["session_id"]
        state = self.sessions.get(sid)
        if state is None:
            raise ApiError(UNKNOWN_SESSION)

        ev_type = event["type"]
        if ev_type in MONEY:
            if event["account_id"] not in state.accounts:
                raise ApiError(UNKNOWN_ACCOUNT)
            if ev_type == "TRANSFER" and event["rail"] == "INTERNAL":
                if event["counterparty"]["account_id"] not in state.accounts:
                    raise ApiError(UNKNOWN_ACCOUNT)

        state.last_touch = time.monotonic()
        return state

    def evict_expired(self, now: float | None = None) -> int:
        """Drop sessions past TTL after SESSION_END or idle TTL. Returns evicted count."""
        now = time.monotonic() if now is None else now
        to_delete = [
            sid
            for sid, st in self.sessions.items()
            if (st.ended_at is not None and now - st.ended_at > config.SESSION_TTL_AFTER_END_S)
            or (now - st.last_touch > config.SESSION_IDLE_TTL_S)
        ]
        for sid in to_delete:
            del self.sessions[sid]
        return len(to_delete)


store = SessionStore()
