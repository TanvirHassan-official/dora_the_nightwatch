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
    assert c.get("/openapi.json").status_code == 404
