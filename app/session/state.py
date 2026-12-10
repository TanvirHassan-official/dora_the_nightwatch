"""P2: SessionState, Account, Hold, Pending, StoredResponse dataclasses. See docs/phases/P2-sessions-sequencer.md."""
import asyncio
from dataclasses import dataclass, field
import time
from typing import Any


@dataclass
class Account:
    account_id: str
    customer_id: str
    balance: int
    frozen: bool = False


@dataclass
class Hold:
    account_id: str
    amount: int
    internal_to: str | None = None
    open: bool = True


@dataclass
class StoredResponse:
    fingerprint: str
    status: int
    body: dict[str, Any]


@dataclass
class Pending:
    event: dict[str, Any]
    fingerprint: str
    arrival_monotonic: float
    future: asyncio.Future
    compile_task: asyncio.Task | None = None


@dataclass
class SessionState:
    session_id: str
    config: dict[str, Any]
    gap_timeout_s: float
    hold_cap: int
    accounts: dict[str, Account]
    default: dict[str, str]
    ruleset: dict[str, Any] | None = None
    next_seq: int = 1
    processed: dict[int, StoredResponse] = field(default_factory=dict)
    given_up: set[int] = field(default_factory=set)
    pending: dict[int, Pending] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    events_by_seq: dict[int, dict[str, Any]] = field(default_factory=dict)
    holds: dict[int, Hold] = field(default_factory=dict)
    hold_used: dict[str, int] = field(default_factory=dict)
    confirmed_fraud: set[str] = field(default_factory=set)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    ended_at: float | None = None
    last_touch: float = field(default_factory=time.monotonic)
