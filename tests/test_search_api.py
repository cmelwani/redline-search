import uuid

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def unique_word() -> str:
    """A word no other test's documents contain (the store is shared across tests)."""
    return "zq" + uuid.uuid4().hex[:10]


def create_doc(text: str) -> dict:
    return client.post("/documents", json={"text": text}).json()


def search(**params):
    return client.get("/search", params=params)


# ---------- Searching ----------


def test_search_across_all_documents():
    word = unique_word()
    a = create_doc(f"The {word} shall pay.")
    b = create_doc(f"{word} and {word} again.")
    r = search(q=word)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3
    assert [h["documentId"] for h in body["hits"]] == [
        b["id"],
        b["id"],
        a["id"],
    ]  # most matches first


def test_hit_fields_are_camel_case_and_exact():
    doc = create_doc("The Customer shall pay the customer fee.")
    r = client.get(f"/documents/{doc['id']}/search", params={"q": "CUSTOMER"})
    first = r.json()["hits"][0]
    assert (
        first
        == {
            "documentId": doc["id"],
            "version": 1,
            "matchedText": "Customer",
            "start": 4,
            "end": 12,
            "occurrence": 1,
            "snippet": "The Customer shall pay the customer fee.",  # "customer" isn't an exact repeat
            "snippetStart": 0,
        }
    )


def test_document_ids_limit_the_scope():
    word = unique_word()
    a = create_doc(f"{word}.")
    create_doc(f"{word}.")
    c = create_doc(f"{word}.")
    r = search(
        q=word, documentIds=f"{a['id']}, {c['id']},{a['id']}"
    )  # spaces + a repeat
    assert {h["documentId"] for h in r.json()["hits"]} == {a["id"], c["id"]}


def test_unknown_document_ids_are_404():
    doc = create_doc("text")
    r = search(q="text", documentIds=f"{doc['id']},doc_missing")
    assert r.status_code == 404
    assert r.json()["errorCode"] == "DOCUMENT_NOT_FOUND"
    assert r.json()["details"] == {"documentIds": ["doc_missing"]}


def test_single_document_search_on_unknown_document_is_404():
    r = client.get("/documents/doc_missing/search", params={"q": "x"})
    assert r.status_code == 404


def test_pagination():
    word = unique_word()
    doc = create_doc(" ".join([word] * 5))
    r = client.get(
        f"/documents/{doc['id']}/search", params={"q": word, "limit": 2, "offset": 3}
    )
    body = r.json()
    assert (body["total"], body["limit"], body["offset"]) == (5, 2, 3)
    assert len(body["hits"]) == 2


# ---------- The index follows every change ----------


def test_search_reflects_changes():
    doc = create_doc("The Customer shall pay the Customer fee.")
    client.post(
        f"/documents/{doc['id']}/changes",
        json={
            "baseVersion": 1,
            "changes": [
                {
                    "target": {"text": "Customer", "occurrence": "all"},
                    "replacement": "Client",
                }
            ],
        },
    )
    search_doc = lambda q: client.get(
        f"/documents/{doc['id']}/search", params={"q": q}
    ).json()
    assert search_doc("customer")["total"] == 0
    hits = search_doc("client")["hits"]
    assert len(hits) == 2 and all(h["version"] == 2 for h in hits)


def test_failed_change_leaves_search_unchanged():
    doc = create_doc("The Customer shall pay the Customer fee.")
    r = client.post(
        f"/documents/{doc['id']}/changes",
        json={
            "baseVersion": 1,
            "changes": [
                {"target": {"text": "Customer"}, "replacement": "Client"}
            ],  # ambiguous
        },
    )
    assert r.status_code == 422
    body = client.get(f"/documents/{doc['id']}/search", params={"q": "customer"}).json()
    assert body["total"] == 2 and body["hits"][0]["version"] == 1


def test_search_then_edit_round_trip():
    """Search, then send the hit back as a change (a person; the agent would suggest)."""
    doc = create_doc("Fees are due within 30 days. Notice takes 30 days.")
    hit = client.get(f"/documents/{doc['id']}/search", params={"q": "30 days"}).json()[
        "hits"
    ][1]
    r = client.post(
        f"/documents/{doc['id']}/changes",
        json={
            "baseVersion": hit["version"],
            "changes": [
                {
                    "target": {
                        "text": hit["matchedText"],
                        "occurrence": hit["occurrence"],
                    },
                    "replacement": "60 days",
                }
            ],
        },
    )
    assert r.status_code == 201
    assert r.json()["text"] == "Fees are due within 30 days. Notice takes 60 days."


# ---------- Validation (400) ----------


def assert_invalid(r):
    assert r.status_code == 400, r.json()
    assert r.json()["errorCode"] == "INVALID_PAYLOAD"


def test_missing_query_is_invalid():
    assert_invalid(client.get("/search"))


def test_query_without_words_is_invalid():
    assert_invalid(search(q="  !!! "))


def test_limit_and_offset_bounds():
    assert_invalid(search(q="x", limit=0))
    assert_invalid(search(q="x", limit=101))
    assert_invalid(search(q="x", offset=-1))
    assert_invalid(search(q="x", limit="ten"))
