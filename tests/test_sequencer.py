import asyncio
import json
import os
import time

import httpx
import pytest

from app.compiler import llm, service
from app.main import app
from app.session.store import store
from tests.fixtures.events import make_event


@pytest.fixture(autouse=True)
def _clear_store(monkeypatch):
    store.sessions.clear()
    service.CACHE.clear()
    if not os.getenv("ANTHROPIC_API_KEY"):
        async def _fake_translate(text, timeout_s=None, retry_error=None):
            return json.dumps({
                "when": {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": False,
            })
        monkeypatch.setattr(llm, "translate", _fake_translate)
    yield
    store.sessions.clear()
    service.CACHE.clear()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _start_ev(sid: str = "S-1", gap_ms: int = 200, balance: int = 80000) -> dict:
    ev = make_event("SESSION_START", session_id=sid, seq=1)
    ev["config"]["gap_timeout_ms"] = gap_ms
    ev["config"]["accounts"] = [{"account_id": "A-113", "customer_id": "C-113", "balance": balance}]
    return ev


async def test_in_order_1_to_5():
    async with _client() as c:
        r1 = await c.post("/decide", json=_start_ev("S-in"))
        r2 = await c.post("/decide", json=make_event("LOGIN", session_id="S-in", seq=2))
        r3 = await c.post("/decide", json=make_event("SIM_SWAP", session_id="S-in", seq=3))
        r4 = await c.post("/decide", json=make_event("TRANSFER", session_id="S-in", seq=4))
        r5 = await c.post("/decide", json=make_event("SESSION_END", session_id="S-in", seq=5))
        for r in (r1, r2, r3, r4, r5):
            assert r.status_code == 200
        assert [e["seq"] for e in store.sessions["S-in"].history] == [1, 2, 3, 4, 5]


async def test_ooo_staggered_processed_in_order():
    async with _client() as c:
        assert (await c.post("/decide", json=_start_ev("S-ooo", gap_ms=300))).status_code == 200

        async def send_3_then_2():
            t3 = asyncio.create_task(c.post("/decide", json=make_event("SIM_SWAP", session_id="S-ooo", seq=3)))
            await asyncio.sleep(0.05)
            t2 = asyncio.create_task(c.post("/decide", json=make_event("LOGIN", session_id="S-ooo", seq=2)))
            return await asyncio.gather(t3, t2)

        t0 = time.monotonic()
        r3, r2 = await send_3_then_2()
        elapsed = time.monotonic() - t0
        assert r2.status_code == 200 and r3.status_code == 200
        assert elapsed < 0.25  # did not wait for gap timeout
        assert [e["seq"] for e in store.sessions["S-ooo"].history] == [1, 2, 3]


async def test_lost_seq_gap_timeout_and_stale():
    async with _client() as c:
        await c.post("/decide", json=_start_ev("S-lost", gap_ms=200))
        await c.post("/decide", json=make_event("LOGIN", session_id="S-lost", seq=2))

        t0 = time.monotonic()
        r4 = await c.post("/decide", json=make_event("SIM_SWAP", session_id="S-lost", seq=4))
        elapsed = time.monotonic() - t0
        assert r4.status_code == 200
        assert elapsed >= 0.18  # >= 0.9 * 200ms
        assert elapsed < 8.0

        r3 = await c.post("/decide", json=make_event("LOGIN", session_id="S-lost", seq=3))
        assert r3.status_code == 409 and r3.json() == {"error": "STALE_SEQ"}
        assert [e["seq"] for e in store.sessions["S-lost"].history] == [1, 2, 4]


async def test_hole_with_two_buffered():
    async with _client() as c:
        await c.post("/decide", json=_start_ev("S-hole2", gap_ms=200))

        t4 = asyncio.create_task(c.post("/decide", json=make_event("SIM_SWAP", session_id="S-hole2", seq=4)))
        await asyncio.sleep(0.03)
        t3 = asyncio.create_task(c.post("/decide", json=make_event("LOGIN", session_id="S-hole2", seq=3)))

        t0 = time.monotonic()
        r4, r3 = await asyncio.gather(t4, t3)
        elapsed = time.monotonic() - t0
        assert r3.status_code == 200 and r4.status_code == 200
        assert elapsed < 8.0
        assert [e["seq"] for e in store.sessions["S-hole2"].history] == [1, 3, 4]

        r2 = await c.post("/decide", json=make_event("LOGIN", session_id="S-hole2", seq=2))
        assert r2.status_code == 409 and r2.json() == {"error": "STALE_SEQ"}


async def test_duplicate_processed_and_payload_mismatch():
    async with _client() as c:
        await c.post("/decide", json=_start_ev("S-dup", gap_ms=200))
        ev2 = make_event("TRANSFER", session_id="S-dup", seq=2, amount=5000)
        r2a = await c.post("/decide", json=ev2)
        assert r2a.status_code == 200

        ev2_replay = dict(ev2, received_at="2026-12-10T23:55:00+06:00")
        r2b = await c.post("/decide", json=ev2_replay)
        assert r2b.status_code == 200 and r2b.json() == r2a.json()

        ev2_diff = dict(ev2, amount=6000)
        r_mis = await c.post("/decide", json=ev2_diff)
        assert r_mis.status_code == 409 and r_mis.json() == {"error": "PAYLOAD_MISMATCH"}
        assert len(store.sessions["S-dup"].history) == 2
        assert store.sessions["S-dup"].history[1]["amount"] == 5000


async def test_duplicate_while_buffered():
    async with _client() as c:
        await c.post("/decide", json=_start_ev("S-bufdup", gap_ms=300))
        ev3 = make_event("TRANSFER", session_id="S-bufdup", seq=3, amount=7000)
        ev3_dup = dict(ev3, received_at="2026-12-10T23:59:00+06:00")

        t3a = asyncio.create_task(c.post("/decide", json=ev3))
        await asyncio.sleep(0.03)
        t3b = asyncio.create_task(c.post("/decide", json=ev3_dup))
        await asyncio.sleep(0.03)
        t3_bad = asyncio.create_task(c.post("/decide", json=dict(ev3, amount=8000)))
        r_bad = await t3_bad
        assert r_bad.status_code == 409 and r_bad.json() == {"error": "PAYLOAD_MISMATCH"}

        r2 = await c.post("/decide", json=make_event("LOGIN", session_id="S-bufdup", seq=2))
        r3a, r3b = await asyncio.gather(t3a, t3b)
        assert r2.status_code == 200
        assert r3a.status_code == 200 and r3b.status_code == 200
        assert r3a.json() == r3b.json()


async def test_400_does_not_consume_seq():
    async with _client() as c:
        await c.post("/decide", json=_start_ev("S-400", gap_ms=200))
        await c.post("/decide", json=make_event("LOGIN", session_id="S-400", seq=2))

        bad = make_event("TRANSFER", session_id="S-400", seq=3, amount=-10)
        r_bad = await c.post("/decide", json=bad)
        assert r_bad.status_code == 400 and r_bad.json() == {"error": "INVALID_FIELD"}

        ok = make_event("TRANSFER", session_id="S-400", seq=3, amount=1000)
        r_ok = await c.post("/decide", json=ok)
        assert r_ok.status_code == 200


async def test_unknown_session_and_unknown_account():
    async with _client() as c:
        r_nosess = await c.post("/decide", json=make_event("LOGIN", session_id="NOPE", seq=2))
        assert r_nosess.status_code == 400 and r_nosess.json() == {"error": "UNKNOWN_SESSION"}

        await c.post("/decide", json=_start_ev("S-acct", gap_ms=200))
        r_noacct = await c.post("/decide", json=make_event("TRANSFER", session_id="S-acct", seq=2, account_id="A-999"))
        assert r_noacct.status_code == 400 and r_noacct.json() == {"error": "UNKNOWN_ACCOUNT"}

        internal_bad = make_event("TRANSFER", session_id="S-acct", seq=2, rail="INTERNAL")
        internal_bad["counterparty"]["account_id"] = "A-999"
        r_int = await c.post("/decide", json=internal_bad)
        assert r_int.status_code == 400 and r_int.json() == {"error": "UNKNOWN_ACCOUNT"}


async def test_session_isolation_concurrent():
    async with _client() as c:
        await asyncio.gather(
            c.post("/decide", json=_start_ev("S-iso-1", gap_ms=200, balance=10000)),
            c.post("/decide", json=_start_ev("S-iso-2", gap_ms=200, balance=50000)),
        )
        r1, r2 = await asyncio.gather(
            c.post("/decide", json=make_event("TRANSFER", session_id="S-iso-1", seq=2, amount=2000)),
            c.post("/decide", json=make_event("TRANSFER", session_id="S-iso-2", seq=2, amount=2000)),
        )
        assert r1.status_code == 200 and r2.status_code == 200
        assert store.sessions["S-iso-1"].accounts["A-113"].balance == 8000
        assert store.sessions["S-iso-2"].accounts["A-113"].balance == 48000


async def test_session_start_duplicate_and_bad_seq():
    async with _client() as c:
        s1 = _start_ev("S-startdup", gap_ms=200)
        r1 = await c.post("/decide", json=s1)
        assert r1.status_code == 200
        r1_dup = await c.post("/decide", json=dict(s1, received_at="2026-12-10T22:31:00+06:00"))
        assert r1_dup.status_code == 200 and r1_dup.json() == r1.json()
        s1_diff = _start_ev("S-startdup", gap_ms=300)
        r1_mis = await c.post("/decide", json=s1_diff)
        assert r1_mis.status_code == 409 and r1_mis.json() == {"error": "PAYLOAD_MISMATCH"}

        bad_start = _start_ev("S-badseq")
        bad_start["seq"] = 2
        r_bad = await c.post("/decide", json=bad_start)
        assert r_bad.status_code == 400 and r_bad.json() == {"error": "INVALID_FIELD"}
