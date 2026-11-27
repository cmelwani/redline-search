from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


# TODO: get rid of sample
SAMPLE = "The Customer shall pay within 30 days."


def create(text: str = SAMPLE):
    return client.post("/documents", json={"text": text})


def test_create_document():
    r = create()
    assert r.status_code == 201
    body = r.json()
    assert body["id"].startswith("doc_")
    assert body["version"] == 1
    assert body["text"] == SAMPLE
    assert "createdAt" in body and "updatedAt" in body


def test_get_document_returns_what_was_created():
    created = create().json()
    r = client.get(f"/documents/{created['id']}")
    assert r.status_code == 200
    assert r.json() == created


def test_unknown_document_is_404():
    r = client.get("/documents/doc_missing")
    assert r.status_code == 404
    body = r.json()
    assert body["code"] == 404
    assert body["errorCode"] == "DOCUMENT_NOT_FOUND"
    assert body["details"] == {"documentId": "doc_missing"}


def test_missing_text_is_invalid_payload():
    r = client.post("/documents", json={})
    assert r.status_code == 400
    body = r.json()
    assert body["errorCode"] == "INVALID_PAYLOAD"
    assert body["details"]["issues"][0]["loc"] == ["body", "text"]


def test_wrong_type_is_invalid_payload():
    r = client.post("/documents", json={"text": 123})
    assert r.status_code == 400


def test_unknown_field_is_invalid_payload():
    r = client.post("/documents", json={"text": "hi", "txt": "typo"})
    assert r.status_code == 400
