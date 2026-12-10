import asyncio
import json
import os
import random
import time

import httpx
import pytest

from app.compiler import llm, service
from app.main import app
from app.session.store import store
from tests.fixtures.events import make_event


@pytest.fixture(autouse=True)
def _reset_state():
    store.sessions.clear()
    service.CACHE.clear()
    yield
    store.sessions.clear()
    service.CACHE.clear()


_NIGHT0_R_ATO_02_AST = {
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

_NIGHT0_R_ATO_03_AST = {
    "when": {
        "all": [
            {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        ]
    },
    "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
    "stop": False,
}


def _maybe_mock_llm(monkeypatch):
    if os.getenv("GEMINI_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("BASE_URL"):
        return

    async def fake_translate(text: str, timeout_s=None, retry_error=None) -> str:
        if "failed to log in" in text:
            return json.dumps(_NIGHT0_R_ATO_03_AST)
        if "SIM was swapped" in text or "SIM swap" in text:
            return json.dumps(_NIGHT0_R_ATO_02_AST)
        return json.dumps({
            "when": {"all": []},
            "then": {"decision": "APPROVE", "reason": "NONE", "freeze": False},
            "stop": False,
        })

    monkeypatch.setattr(llm, "translate", fake_translate)


def _client() -> httpx.AsyncClient:
    base_url = os.getenv("BASE_URL")
    if base_url:
        return httpx.AsyncClient(base_url=base_url, timeout=10.0)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _assert_graded_match(actual: dict, expected: dict):
    for key in ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts", "error"):
        if key in expected:
            assert actual.get(key) == expected[key], f"mismatch on {key}: {actual.get(key)} != {expected[key]}"


async def test_night0_replay_and_synthetic_edge_cases(night0, monkeypatch):
    _maybe_mock_llm(monkeypatch)
    deliveries = night0["deliveries"]
    sid = f"S-night0-{int(time.time() * 1000)}" if os.getenv("BASE_URL") else deliveries[0]["event"]["session_id"]

    def with_sid(ev: dict) -> dict:
        copy_ev = json.loads(json.dumps(ev))
        copy_ev["session_id"] = sid
        return copy_ev

    seq6_ev = None
    seq6_resp = None

    async with _client() as c:
        i = 0
        while i < len(deliveries):
            d = deliveries[i]
            if d["wave"] == "ooo":
                block = d["block"]
                group = []
                while i < len(deliveries) and deliveries[i].get("wave") == "ooo" and deliveries[i].get("block") == block:
                    group.append(deliveries[i])
                    i += 1

                async def send_staggered(idx: int, item: dict):
                    if idx > 0:
                        await asyncio.sleep(0.05 * idx)
                    return await c.post("/decide", json=with_sid(item["event"]))

                resps = await asyncio.gather(*(send_staggered(idx, item) for idx, item in enumerate(group)))
                for item, r in zip(group, resps):
                    assert r.status_code == item["status"]
                    _assert_graded_match(r.json(), item["body"])
            else:
                ev = with_sid(d["event"])
                r = await c.post("/decide", json=ev)
                assert r.status_code == d["status"]
                _assert_graded_match(r.json(), d["body"])
                if ev["seq"] == 6:
                    seq6_ev = ev
                    seq6_resp = r.json()
                i += 1

        # Synthetic 1: duplicate seq 6 with new received_at -> identical body
        dup_ev = dict(seq6_ev, received_at="2026-12-10T23:59:59+06:00")
        r_dup = await c.post("/decide", json=dup_ev)
        assert r_dup.status_code == 200
        assert r_dup.json() == seq6_resp

        # Synthetic 2: payload mismatch seq 6 -> 409 PAYLOAD_MISMATCH
        mis_ev = dict(seq6_ev, amount=16000)
        r_mis = await c.post("/decide", json=mis_ev)
        assert r_mis.status_code == 409 and r_mis.json() == {"error": "PAYLOAD_MISMATCH"}

        # Synthetic 3: drop seq 3 -> seq 4 answered after ~1.5 s, then seq 3 -> 409 STALE_SEQ
        sid_drop = f"{sid}-drop"
        s1 = json.loads(json.dumps(deliveries[0]["event"]))
        s1["session_id"] = sid_drop
        assert (await c.post("/decide", json=s1)).status_code == 200
        s2 = json.loads(json.dumps(deliveries[1]["event"]))
        s2["session_id"] = sid_drop
        assert (await c.post("/decide", json=s2)).status_code == 200

        s4 = json.loads(json.dumps(deliveries[3]["event"]))
        s4["session_id"] = sid_drop
        t0 = time.monotonic()
        r4 = await c.post("/decide", json=s4)
        elapsed = time.monotonic() - t0
        assert r4.status_code == 200
        assert 1.3 <= elapsed < 8.0

        s3 = json.loads(json.dumps(deliveries[2]["event"]))
        s3["session_id"] = sid_drop
        r3 = await c.post("/decide", json=s3)
        assert r3.status_code == 409 and r3.json() == {"error": "STALE_SEQ"}


async def test_load_3x30_concurrent_transfers(monkeypatch):
    _maybe_mock_llm(monkeypatch)
    opening = 50000
    amount = 3000

    async def run_session(idx: int):
        sid = f"S-load-{idx}"
        async with _client() as c:
            start = make_event("SESSION_START", session_id=sid, seq=1)
            start["config"]["accounts"] = [{"account_id": "A-113", "customer_id": "C-113", "balance": opening}]
            start["config"]["rules"]["rules"] = []  # default APPROVE
            assert (await c.post("/decide", json=start)).status_code == 200

            async def send_one(seq: int):
                t0 = time.monotonic()
                ev = make_event(
                    "TRANSFER",
                    session_id=sid,
                    seq=seq,
                    ts=f"2026-12-10T23:00:{seq:02d}+06:00",
                    amount=amount,
                )
                r = await c.post("/decide", json=ev)
                dt = time.monotonic() - t0
                return r, dt

            results = await asyncio.gather(*(send_one(s) for s in range(2, 32)))
            approved_total = 0
            for r, dt in results:
                assert r.status_code == 200
                assert dt < 8.0
                body = r.json()
                assert body["balance_after"] >= 0
                if body["decision"] == "APPROVE":
                    approved_total += amount
            assert approved_total <= opening
            assert approved_total == (opening // amount) * amount

    await asyncio.gather(*(run_session(i) for i in range(3)))


async def test_fuzz_200_malformed_bodies():
    rng = random.Random(42)
    async with _client() as c:
        for i in range(200):
            choice = i % 5
            if choice == 0:
                raw = os.urandom(rng.randint(0, 64))
            elif choice == 1:
                raw = b'{"type": "TRANSFER", "amount": NaN}'
            elif choice == 2:
                raw = json.dumps([1, 2, rng.randint(0, 100)]).encode()
            elif choice == 3:
                raw = json.dumps({"session_id": None, "seq": True, "type": rng.choice(["TRANSFER", "NOPE", 123])}).encode()
            else:
                raw = (b"{" * 80) + b'"a":1' + (b"}" * 80)
            r = await c.post("/decide", content=raw, headers={"content-type": "application/json"})
            assert r.status_code < 500
            data = r.json()
            assert isinstance(data, dict)
