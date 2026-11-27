import threading

from fastapi.testclient import TestClient

from app.core.changes import Change, TextTarget
from app.errors import VersionConflictError
from app.main import app
from app.store import DocumentStore

client = TestClient(app)

TEXT = "The Customer shall pay the Customer fee within 30 days."


def create_doc(text: str = TEXT) -> dict:
    return client.post("/documents", json={"text": text}).json()


def post_changes(doc_id: str, base_version: int, changes: list[dict], **extra):
    body = {"baseVersion": base_version, "changes": changes, **extra}
    return client.post(f"/documents/{doc_id}/changes", json=body)


def quote(text: str, replacement: str, **options) -> dict:
    return {"target": {"text": text, **options}, "replacement": replacement}


# ---------- Happy path ----------


def test_apply_change_creates_new_version():
    doc = create_doc()
    r = post_changes(doc["id"], 1, [quote("30 days", "45 days")])
    assert r.status_code == 201
    body = r.json()
    assert body["version"] == 2
    assert body["text"] == "The Customer shall pay the Customer fee within 45 days."
    assert body["applied"] == [
        {
            "index": 0,
            "start": 47,
            "end": 54,
            "newStart": 47,
            "newEnd": 54,
            "oldText": "30 days",
            "newText": "45 days",
        }
    ]


def test_get_document_shows_the_new_version():
    doc = create_doc()
    post_changes(doc["id"], 1, [quote("30 days", "45 days")])
    r = client.get(f"/documents/{doc['id']}")
    assert r.json()["version"] == 2
    assert "45 days" in r.json()["text"]


def test_range_target_through_the_api():
    doc = create_doc()
    r = post_changes(
        doc["id"], 1, [{"target": {"start": 0, "end": 3}, "replacement": "This"}]
    )
    assert r.status_code == 201
    assert r.json()["text"].startswith("This Customer")


def test_sequential_batches_build_on_each_other():
    doc = create_doc()
    post_changes(doc["id"], 1, [quote("30 days", "45 days")])
    r = post_changes(doc["id"], 2, [quote("Customer", "Client", occurrence="all")])
    assert r.json()["version"] == 3
    assert r.json()["text"] == "The Client shall pay the Client fee within 45 days."


# ---------- History ----------


def test_history_lists_every_version_in_order():
    doc = create_doc()
    post_changes(
        doc["id"],
        1,
        [quote("30 days", "45 days")],
        author="agent-7",
        reason="Playbook: 45-day payment terms",
    )
    r = client.get(f"/documents/{doc['id']}/changes")
    assert r.status_code == 200
    versions = r.json()["versions"]
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[0]["changes"] == []
    assert versions[1]["author"] == "agent-7"
    assert versions[1]["reason"] == "Playbook: 45-day payment terms"
    assert versions[1]["changes"][0]["oldText"] == "30 days"
    assert "createdAt" in versions[1]


def test_history_of_unknown_document_is_404():
    r = client.get("/documents/doc_missing/changes")
    assert r.status_code == 404
    assert r.json()["errorCode"] == "DOCUMENT_NOT_FOUND"


# ---------- Errors: nothing is saved ----------


def test_stale_base_version_is_409_and_nothing_changes():
    doc = create_doc()
    post_changes(doc["id"], 1, [quote("30 days", "45 days")])
    r = post_changes(doc["id"], 1, [quote("Customer", "Client", occurrence=1)])
    assert r.status_code == 409
    body = r.json()
    assert body["errorCode"] == "VERSION_CONFLICT"
    assert body["details"] == {"currentVersion": 2, "baseVersion": 1}
    assert client.get(f"/documents/{doc['id']}").json()["version"] == 2


def test_engine_error_comes_back_in_error_shape_and_nothing_changes():
    doc = create_doc()
    r = post_changes(doc["id"], 1, [quote("Customer", "Client")])
    assert r.status_code == 422
    body = r.json()
    assert body["errorCode"] == "AMBIGUOUS_MATCH"
    assert body["details"]["count"] == 2
    after = client.get(f"/documents/{doc['id']}").json()
    assert after["version"] == 1
    assert after["text"] == TEXT
    assert len(client.get(f"/documents/{doc['id']}/changes").json()["versions"]) == 1


def test_one_bad_change_rejects_the_whole_batch():
    doc = create_doc()
    r = post_changes(
        doc["id"], 1, [quote("30 days", "45 days"), quote("Vendor", "Supplier")]
    )
    assert r.status_code == 422
    assert r.json()["details"]["changeIndex"] == 1
    assert client.get(f"/documents/{doc['id']}").json()["text"] == TEXT


def test_out_of_range_is_422():
    doc = create_doc()
    r = post_changes(
        doc["id"], 1, [{"target": {"start": 0, "end": 999}, "replacement": "x"}]
    )
    assert r.status_code == 422
    assert r.json()["errorCode"] == "INVALID_RANGE"


def test_changes_on_unknown_document_is_404():
    r = post_changes("doc_missing", 1, [quote("30 days", "45 days")])
    assert r.status_code == 404


# ---------- Payload validation (400) ----------


def assert_invalid(r):
    assert r.status_code == 400, r.json()
    assert r.json()["errorCode"] == "INVALID_PAYLOAD"


def test_missing_base_version_is_invalid():
    doc = create_doc()
    assert_invalid(
        client.post(
            f"/documents/{doc['id']}/changes",
            json={"changes": [quote("30 days", "45 days")]},
        )
    )


def test_empty_changes_list_is_invalid():
    doc = create_doc()
    assert_invalid(post_changes(doc["id"], 1, []))


def test_too_many_changes_is_invalid():
    doc = create_doc()
    assert_invalid(post_changes(doc["id"], 1, [quote("30 days", "45 days")] * 501))


def test_empty_target_text_is_invalid():
    doc = create_doc()
    assert_invalid(post_changes(doc["id"], 1, [quote("", "x")]))


def test_occurrence_and_context_together_is_invalid():
    doc = create_doc()
    assert_invalid(
        post_changes(
            doc["id"],
            1,
            [quote("Customer", "Client", occurrence=1, context="the Customer fee")],
        )
    )


def test_occurrence_as_string_number_is_invalid():
    doc = create_doc()
    assert_invalid(
        post_changes(doc["id"], 1, [quote("Customer", "Client", occurrence="2")])
    )


def test_target_with_both_text_and_range_is_invalid():
    doc = create_doc()
    assert_invalid(
        post_changes(
            doc["id"],
            1,
            [{"target": {"text": "The", "start": 0, "end": 3}, "replacement": "This"}],
        )
    )


def test_unknown_field_in_change_is_invalid():
    doc = create_doc()
    assert_invalid(
        post_changes(
            doc["id"], 1, [{"target": {"text": "30 days"}, "replacment": "45 days"}]
        )
    )


# ---------- Concurrency ----------


def test_concurrent_writers_on_same_version_exactly_one_wins():
    store = DocumentStore()
    doc = store.create(TEXT)
    results: list[str] = []
    barrier = threading.Barrier(8)

    def writer(n: int) -> None:
        barrier.wait()
        try:
            store.apply(doc.id, 1, [Change(TextTarget("30 days"), f"{n} days")])
            results.append("ok")
        except VersionConflictError:
            results.append("conflict")

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count("ok") == 1
    assert results.count("conflict") == 7
    assert store.get(doc.id).version == 2
