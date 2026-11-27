from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_unknown_route_uses_error_shape():
    r = client.get("/nope")
    assert r.status_code == 404
    assert r.json()["errorCode"] == "ROUTE_NOT_FOUND"


def test_wrong_method_uses_error_shape():
    r = client.delete("/documents/doc_1")
    assert r.status_code == 405
    assert r.json()["errorCode"] == "METHOD_NOT_ALLOWED"


def test_validation_errors_do_not_echo_the_request():
    big = "x" * 1_000_000
    r = client.post("/documents", json={"txt": big})  # typo: "txt" instead of "text"
    assert r.status_code == 400
    assert len(r.content) < 2_000  # not the 1MB body sent
    issues = r.json()["details"]["issues"]
    assert {tuple(i["loc"]) for i in issues} == {("body", "text"), ("body", "txt")}
    assert all("input" not in issue for issue in issues)
