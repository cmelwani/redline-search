"""authorType: who made a version, the redlining agent or a person."""

from fastapi.testclient import TestClient

from app.core.changes import Change, TextTarget
from app.main import app
from app.store import DocumentStore

client = TestClient(app)

TEXT = "Customer shall pay within 30 days."
CHANGE = [{"target": {"text": "30 days"}, "replacement": "45 days"}]


def create_doc() -> str:
    return client.post("/documents", json={"text": TEXT}).json()["id"]


def history(doc_id: str) -> list[dict]:
    return client.get(f"/documents/{doc_id}/changes").json()["versions"]


def summary(doc_id: str) -> dict:
    return next(d for d in client.get("/documents").json() if d["id"] == doc_id)


def test_created_version_is_human():
    doc_id = create_doc()
    assert history(doc_id)[0]["authorType"] == "human"


def test_author_type_defaults_to_human():
    doc_id = create_doc()
    r = client.post(
        f"/documents/{doc_id}/changes", json={"baseVersion": 1, "changes": CHANGE}
    )
    assert r.status_code == 201
    assert history(doc_id)[1]["authorType"] == "human"
    assert summary(doc_id)["lastChange"]["authorType"] == "human"


def test_agent_change_is_403_and_saves_nothing():
    """Approve before apply: the agent may only suggest, never change directly."""
    doc_id = create_doc()
    r = client.post(
        f"/documents/{doc_id}/changes",
        json={
            "baseVersion": 1,
            "author": "redline-agent",
            "authorType": "agent",
            "changes": CHANGE,
        },
    )
    assert r.status_code == 403
    body = r.json()
    assert body["errorCode"] == "AGENT_MUST_SUGGEST"
    assert f"/documents/{doc_id}/suggestions" in body["error"]
    doc = client.get(f"/documents/{doc_id}").json()
    assert (doc["version"], doc["text"]) == (1, TEXT)
    assert [v["authorType"] for v in history(doc_id)] == ["human"]
    assert (
        client.get(f"/documents/{doc_id}/search", params={"q": "45"}).json()["total"]
        == 0
    )


def test_accepted_agent_suggestion_is_recorded_as_agent():
    doc_id = create_doc()
    start = TEXT.index("30 days")
    (s,) = client.post(
        f"/documents/{doc_id}/suggestions",
        json={
            "baseVersion": 1,
            "author": "redline-agent",
            "authorType": "agent",
            "suggestions": [
                {
                    "start": start,
                    "end": start + len("30 days"),
                    "replacement": "45 days",
                }
            ],
        },
    ).json()["suggestions"]
    r = client.post(f"/documents/{doc_id}/suggestions/{s['id']}/accept")
    assert r.status_code == 200
    versions = history(doc_id)
    assert [v["authorType"] for v in versions] == ["human", "agent"]
    assert versions[1]["author"] == "redline-agent"
    last = summary(doc_id)["lastChange"]
    assert (last["version"], last["authorType"]) == (2, "agent")


def test_human_after_accepted_agent_suggestion_is_the_latest():
    doc_id = create_doc()
    start = TEXT.index("30 days")
    (s,) = client.post(
        f"/documents/{doc_id}/suggestions",
        json={
            "baseVersion": 1,
            "authorType": "agent",
            "suggestions": [
                {
                    "start": start,
                    "end": start + len("30 days"),
                    "replacement": "45 days",
                }
            ],
        },
    ).json()["suggestions"]
    client.post(f"/documents/{doc_id}/suggestions/{s['id']}/accept")
    client.post(
        f"/documents/{doc_id}/changes",
        json={
            "baseVersion": 2,
            "author": "Reviewer",
            "authorType": "human",
            "changes": [{"target": {"text": "45 days"}, "replacement": "60 days"}],
        },
    )
    assert [v["authorType"] for v in history(doc_id)] == ["human", "agent", "human"]
    assert summary(doc_id)["lastChange"]["authorType"] == "human"


def test_invalid_author_type_is_400_and_saves_nothing():
    doc_id = create_doc()
    for bad in ["robot", "Agent", "", None, 1]:
        r = client.post(
            f"/documents/{doc_id}/changes",
            json={"baseVersion": 1, "authorType": bad, "changes": CHANGE},
        )
        assert r.status_code == 400, bad
        assert r.json()["errorCode"] == "INVALID_PAYLOAD"
    assert client.get(f"/documents/{doc_id}").json()["version"] == 1


def test_store_records_author_type():
    # The store itself accepts "agent": that is how an accepted suggestion is
    # credited. Only the API route refuses an agent's direct change.
    store = DocumentStore()
    doc = store.create(TEXT)
    store.apply(
        doc.id, 1, [Change(TextTarget("30 days"), "45 days")], author_type="agent"
    )
    assert [e.author_type for e in store.history(doc.id)] == ["human", "agent"]
    assert store.list_summaries()[0].last_change.author_type == "agent"
