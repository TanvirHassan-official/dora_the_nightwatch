from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)


def test_health():
    r = c.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_malformed():
    for raw in (b"not json", b"[1,2]", b"NaN", b'"x"'):
        r = c.post("/decide", content=raw)
        assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}


def test_docs_disabled():
    assert c.get("/docs").status_code == 404
    assert c.get("/redoc").status_code == 404
    assert c.get("/openapi.json").status_code == 404


def test_oversize_and_deep_json_rejected():
    big = b'{"x":"' + (b"a" * (256 * 1024 + 10)) + b'"}'
    r_big = c.post("/decide", content=big)
    assert r_big.status_code == 400 and r_big.json() == {"error": "MALFORMED_JSON"}

    deep = (b'{"a":' * 70) + b"1" + (b"}" * 70)
    r_deep = c.post("/decide", content=deep)
    assert r_deep.status_code == 400 and r_deep.json() == {"error": "MALFORMED_JSON"}
