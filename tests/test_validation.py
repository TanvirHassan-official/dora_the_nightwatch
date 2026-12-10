import json
import os
import uuid
import pytest
from fastapi.testclient import TestClient

from app.compiler import llm, service
from app.domain.constants import EVENT_TYPES
from app.main import app
from app.session.store import store
from app.validation.validator import validate
from tests.fixtures.events import make_event

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_store(monkeypatch):
    store.sessions.clear()
    service.CACHE.clear()
    if not os.getenv("ANTHROPIC_API_KEY"):
        async def _fake_translate(text, timeout_s=None, retry_error=None):
            return json.dumps({
                "when": {"all": []},
                "then": {"decision": "APPROVE", "reason": "NONE", "freeze": False},
                "stop": False,
            })
        monkeypatch.setattr(llm, "translate", _fake_translate)
    yield
    store.sessions.clear()
    service.CACHE.clear()


@pytest.mark.parametrize("ev_type", sorted(EVENT_TYPES))
def test_all_15_valid_event_types(ev_type):
    sid = f"S-val-{ev_type}"
    ev = make_event(ev_type, session_id=sid)
    assert validate(ev) is ev
    if ev_type != "SESSION_START":
        assert client.post("/decide", json=make_event("SESSION_START", session_id=sid)).status_code == 200
    r = client.post("/decide", json=ev)
    assert r.status_code == 200


def _required_paths(ev_type: str) -> list[tuple[str, ...]]:
    ev = make_event(ev_type)
    paths: list[tuple[str, ...]] = []

    def walk(d: dict, prefix: tuple[str, ...]):
        for k, v in d.items():
            p = prefix + (k,)
            if p == ("memo",) or p == ("counterparty", "first_seen"):
                continue
            paths.append(p)
            if isinstance(v, dict):
                walk(v, p)
            elif isinstance(v, list) and v and isinstance(v[0], dict):
                for sub_k in v[0]:
                    paths.append(p + (0, sub_k))

    walk(ev, ())
    return paths


def _delete_path(obj: dict, path: tuple):
    cur = obj
    for k in path[:-1]:
        cur = cur[k]
    del cur[path[-1]]


def _null_path(obj: dict, path: tuple):
    cur = obj
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = None


@pytest.mark.parametrize(
    "ev_type,path",
    [(t, p) for t in sorted(EVENT_TYPES) for p in _required_paths(t)],
)
def test_required_fields_missing_or_null(ev_type, path):
    ev1 = make_event(ev_type)
    _delete_path(ev1, path)
    r1 = client.post("/decide", json=ev1)
    assert r1.status_code == 400 and r1.json() == {"error": "MISSING_FIELD"}

    ev2 = make_event(ev_type)
    _null_path(ev2, path)
    r2 = client.post("/decide", json=ev2)
    assert r2.status_code == 400 and r2.json() == {"error": "MISSING_FIELD"}


def test_memo_and_first_seen_rules():
    for ev_type in ("TRANSFER", "MFS_CASHOUT"):
        ev_absent = make_event(ev_type)
        del ev_absent["memo"]
        assert validate(ev_absent) is ev_absent

        ev_null = make_event(ev_type)
        ev_null["memo"] = None
        assert validate(ev_null) is ev_null

        ev_bad = make_event(ev_type)
        ev_bad["memo"] = 123
        r = client.post("/decide", json=ev_bad)
        assert r.status_code == 400 and r.json() == {"error": "INVALID_FIELD"}

    ev_no_fs = make_event("TRANSFER")
    del ev_no_fs["counterparty"]["first_seen"]
    r = client.post("/decide", json=ev_no_fs)
    assert r.status_code == 400 and r.json() == {"error": "MISSING_FIELD"}

    ev_ok_fs = make_event("TRANSFER")
    ev_ok_fs["counterparty"]["first_seen"] = "2026-10-01"
    assert validate(ev_ok_fs) is ev_ok_fs

    ev_bad_fs = make_event("TRANSFER")
    ev_bad_fs["counterparty"]["first_seen"] = "2026-13-01"
    r = client.post("/decide", json=ev_bad_fs)
    assert r.status_code == 400 and r.json() == {"error": "INVALID_FIELD"}


@pytest.mark.parametrize("bad_amount", [0, -5, 10.5, 10.0, "100", True])
def test_invalid_amounts(bad_amount):
    ev = make_event("TRANSFER", amount=bad_amount)
    r = client.post("/decide", json=ev)
    assert r.status_code == 400 and r.json() == {"error": "INVALID_FIELD"}


def test_bigint_amount_passes():
    sid = f"S-{uuid.uuid4().hex[:6]}"
    assert client.post("/decide", json=make_event("SESSION_START", session_id=sid)).status_code == 200
    ev = make_event("TRANSFER", session_id=sid, amount=2**40)
    assert client.post("/decide", json=ev).status_code == 200


@pytest.mark.parametrize(
    "ev_type,mutator",
    [
        ("TRANSFER", lambda e: e.__setitem__("rail", "SWIFT")),
        ("CARD_TXN", lambda e: e.__setitem__("entry_mode", "ATM")),
        ("ANALYST_VERDICT", lambda e: e.__setitem__("verdict", "MAYBE")),
        ("LOGIN", lambda e: e.__setitem__("success", "true")),
        ("TRANSFER", lambda e: e.__setitem__("seq", True)),
        ("TRANSFER", lambda e: e.__setitem__("seq", 0)),
        ("TRANSFER", lambda e: e["customer"].__setitem__("segment", "VIP")),
        ("TRANSFER", lambda e: e["customer"].__setitem__("age_band", "99+")),
        ("ANALYST_VERDICT", lambda e: e.__setitem__("ref_seq", True)),
        ("SESSION_START", lambda e: e["config"].__setitem__("accounts", [])),
    ],
)
def test_invalid_enums_and_types(ev_type, mutator):
    ev = make_event(ev_type)
    mutator(ev)
    r = client.post("/decide", json=ev)
    assert r.status_code == 400 and r.json() == {"error": "INVALID_FIELD"}


@pytest.mark.parametrize(
    "bad_ts",
    [
        "2026-12-10T23:20:00Z",
        "2026-12-10 23:20:00+06:00",
        "2026-12-10T23:20:00.5+06:00",
        "2026-02-30T10:00:00+06:00",
        "2026-12-10T23:20:00+06:00\n",
    ],
)
def test_invalid_timestamps(bad_ts):
    ev = make_event("SESSION_END", ts=bad_ts)
    r = client.post("/decide", json=ev)
    assert r.status_code == 400 and r.json() == {"error": "INVALID_FIELD"}


def test_type_errors():
    ev = make_event("SESSION_END")
    ev["type"] = "FOO"
    r = client.post("/decide", json=ev)
    assert r.status_code == 400 and r.json() == {"error": "UNKNOWN_TYPE"}

    del ev["type"]
    r2 = client.post("/decide", json=ev)
    assert r2.status_code == 400 and r2.json() == {"error": "MISSING_FIELD"}

    ev["type"] = 123
    r3 = client.post("/decide", json=ev)
    assert r3.status_code == 400 and r3.json() == {"error": "INVALID_FIELD"}


def test_unknown_extra_fields_ignored():
    sid = f"S-{uuid.uuid4().hex[:6]}"
    assert client.post("/decide", json=make_event("SESSION_START", session_id=sid)).status_code == 200
    ev = make_event("TRANSFER", session_id=sid)
    ev["extra_top"] = {"anything": [1, 2, 3]}
    ev["customer"]["extra_cust"] = "ignored"
    ev["counterparty"]["extra_cp"] = True
    assert client.post("/decide", json=ev).status_code == 200
