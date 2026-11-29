"""Suggestions: proposals that wait for approval, and stay aligned as the document changes."""

import pytest
from fastapi.testclient import TestClient

from app.core.changes import AppliedChange, Change, RangeTarget, TextTarget
from app.core.suggestions import remap_range, spans_overlap
from app.errors import InvalidRangeError
from app.main import app
from app.store import DocumentStore, SuggestionDraft

client = TestClient(app)

TEXT = "The Customer shall pay the fee within 30 days. Governed by Delaware law."


def create_doc(text: str = TEXT) -> str:
    return client.post("/documents", json={"text": text}).json()["id"]


def span(text: str, needle: str) -> tuple[int, int]:
    start = text.index(needle)
    return start, start + len(needle)


def suggest(doc_id: str, items: list[dict], base_version: int = 1, **extra):
    body = {"baseVersion": base_version, "suggestions": items, **extra}
    return client.post(f"/documents/{doc_id}/suggestions", json=body)


def item(needle: str, replacement: str, text: str = TEXT, **extra) -> dict:
    start, end = span(text, needle)
    return {"start": start, "end": end, "replacement": replacement, **extra}


def pending(doc_id: str, status: str | None = None) -> list[dict]:
    path = f"/documents/{doc_id}/suggestions" + (f"?status={status}" if status else "")
    r = client.get(path)
    assert r.status_code == 200
    return r.json()["suggestions"]


def edit(doc_id: str, base_version: int, needle: str, replacement: str):
    r = client.post(
        f"/documents/{doc_id}/changes",
        json={
            "baseVersion": base_version,
            "changes": [{"target": {"text": needle}, "replacement": replacement}],
        },
    )
    assert r.status_code == 201, r.json()
    return r.json()


def text_of(doc_id: str) -> str:
    return client.get(f"/documents/{doc_id}").json()["text"]


# ---------- Create ----------


def test_create_does_not_change_the_document():
    doc_id = create_doc()
    r = suggest(
        doc_id,
        [item("30", "45", note="Playbook: 45-day terms")],
        author="redline-agent",
        authorType="agent",
    )
    assert r.status_code == 201
    (s,) = r.json()["suggestions"]
    start, end = span(TEXT, "30")
    assert s["id"].startswith("sug_")
    assert {
        k: s[k] for k in ("documentId", "start", "end", "oldText", "replacement")
    } == {
        "documentId": doc_id,
        "start": start,
        "end": end,
        "oldText": "30",
        "replacement": "45",
    }
    assert s["note"] == "Playbook: 45-day terms"
    assert (s["author"], s["authorType"], s["status"], s["baseVersion"]) == (
        "redline-agent",
        "agent",
        "pending",
        1,
    )
    doc = client.get(f"/documents/{doc_id}").json()
    assert doc["version"] == 1
    assert doc["text"] == TEXT


def test_author_type_defaults_to_human_and_insertions_are_allowed():
    doc_id = create_doc()
    at = TEXT.index(" days")
    r = suggest(doc_id, [{"start": at, "end": at, "replacement": " calendar"}])
    assert r.status_code == 201
    (s,) = r.json()["suggestions"]
    assert s["authorType"] == "human"
    assert s["oldText"] == ""
    assert s["note"] is None


def test_stale_base_version_is_409():
    doc_id = create_doc()
    edit(doc_id, 1, "fee", "fees")
    r = suggest(doc_id, [item("30", "45")], base_version=1)
    assert r.status_code == 409
    assert r.json()["errorCode"] == "VERSION_CONFLICT"
    assert r.json()["details"]["currentVersion"] == 2


def test_range_outside_document_is_invalid_range():
    doc_id = create_doc()
    r = suggest(doc_id, [{"start": 0, "end": 9999, "replacement": "x"}])
    assert r.status_code == 422
    assert r.json()["errorCode"] == "INVALID_RANGE"


def test_overlapping_suggestions_in_one_request_are_rejected():
    doc_id = create_doc()
    r = suggest(
        doc_id, [item("Customer shall", "Client must"), item("shall pay", "must pay")]
    )
    assert r.status_code == 422
    assert r.json()["errorCode"] == "OVERLAPPING_CHANGES"
    assert pending(doc_id) == []  # all or nothing


def test_overlap_with_a_pending_suggestion_is_422():
    doc_id = create_doc()
    assert suggest(doc_id, [item("30 days", "45 days")]).status_code == 201
    r = suggest(doc_id, [item("days", "business days")])
    assert r.status_code == 422
    body = r.json()
    assert body["errorCode"] == "OVERLAPPING_SUGGESTION"
    assert body["details"]["suggestionId"] == pending(doc_id)[0]["id"]


def test_touching_a_pending_suggestion_is_fine():
    doc_id = create_doc()
    assert suggest(doc_id, [item("30", "45")]).status_code == 201
    r = suggest(doc_id, [item(" days", " business days")])  # starts where "30" ends
    assert r.status_code == 201


def test_suggestion_that_changes_nothing_is_400():
    doc_id = create_doc()
    r = suggest(doc_id, [{"start": 3, "end": 3, "replacement": ""}])
    assert r.status_code == 400
    assert r.json()["errorCode"] == "INVALID_PAYLOAD"


def test_bad_payloads_are_400():
    doc_id = create_doc()
    assert suggest(doc_id, []).status_code == 400  # at least one
    assert suggest(doc_id, [item("30", "45")], authorType="robot").status_code == 400
    assert suggest(doc_id, [{**item("30", "45"), "extra": 1}]).status_code == 400
    too_many = [{"start": i, "end": i + 1, "replacement": "x"} for i in range(501)]
    assert suggest(doc_id, too_many).status_code == 400


def test_unknown_document_is_404():
    r = suggest("doc_missing", [item("30", "45")])
    assert r.status_code == 404
    assert r.json()["errorCode"] == "DOCUMENT_NOT_FOUND"


# ---------- List ----------


def test_list_is_ordered_by_start_and_filters_by_status():
    doc_id = create_doc()
    suggest(doc_id, [item("Delaware", "New York")])
    suggest(doc_id, [item("shall", "will")])
    starts = [s["start"] for s in pending(doc_id)]
    assert starts == sorted(starts) and len(starts) == 2

    first = pending(doc_id)[0]["id"]
    client.post(f"/documents/{doc_id}/suggestions/{first}/reject")
    assert [s["oldText"] for s in pending(doc_id)] == ["Delaware"]
    assert [s["oldText"] for s in pending(doc_id, "rejected")] == ["shall"]
    assert len(pending(doc_id, "all")) == 2
    assert (
        client.get(f"/documents/{doc_id}/suggestions?status=bogus").status_code == 400
    )


# ---------- Notes ----------


def test_patch_note_sets_and_clears():
    doc_id = create_doc()
    (s,) = suggest(doc_id, [item("30", "45")]).json()["suggestions"]
    path = f"/documents/{doc_id}/suggestions/{s['id']}"
    r = client.patch(path, json={"note": "Matches our playbook"})
    assert r.status_code == 200
    assert r.json()["note"] == "Matches our playbook"
    assert pending(doc_id)[0]["note"] == "Matches our playbook"
    assert client.patch(path, json={"note": ""}).json()["note"] is None
    assert client.patch(path, json={"note": None}).json()["note"] is None
    assert client.patch(path, json={}).status_code == 400  # note is required


# ---------- Accept / reject ----------


def test_accept_applies_it_as_the_suggesters_change():
    doc_id = create_doc()
    (s,) = suggest(
        doc_id,
        [item("30", "45", note="45-day terms")],
        author="redline-agent",
        authorType="agent",
    ).json()["suggestions"]
    r = client.post(
        f"/documents/{doc_id}/suggestions/{s['id']}/accept",
        json={"reviewer": "Reviewer"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["document"]["version"] == 2
    assert body["document"]["text"] == TEXT.replace("30", "45")
    assert body["suggestion"]["status"] == "accepted"
    assert body["suggestion"]["resolvedBy"] == "Reviewer"

    last = client.get(f"/documents/{doc_id}/changes").json()["versions"][-1]
    assert (last["version"], last["author"], last["authorType"], last["reason"]) == (
        2,
        "redline-agent",
        "agent",
        "45-day terms",
    )
    assert [(c["oldText"], c["newText"]) for c in last["changes"]] == [("30", "45")]
    assert pending(doc_id) == []


def test_accept_without_note_or_body_has_default_reason():
    doc_id = create_doc()
    (s,) = suggest(doc_id, [item("fee", "fees")]).json()["suggestions"]
    assert (
        client.post(f"/documents/{doc_id}/suggestions/{s['id']}/accept").status_code
        == 200
    )
    last = client.get(f"/documents/{doc_id}/changes").json()["versions"][-1]
    assert last["reason"] == "Accepted suggestion"
    assert last["authorType"] == "human"


def test_reject_leaves_the_document_alone():
    doc_id = create_doc()
    (s,) = suggest(doc_id, [item("30", "45")]).json()["suggestions"]
    r = client.post(f"/documents/{doc_id}/suggestions/{s['id']}/reject")
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"
    assert client.get(f"/documents/{doc_id}").json()["version"] == 1


def test_only_pending_suggestions_can_be_accepted():
    doc_id = create_doc()
    (s,) = suggest(doc_id, [item("30", "45")]).json()["suggestions"]
    client.post(f"/documents/{doc_id}/suggestions/{s['id']}/reject")
    for action in ("accept", "reject"):
        r = client.post(f"/documents/{doc_id}/suggestions/{s['id']}/{action}")
        assert r.status_code == 409
        assert r.json()["errorCode"] == "SUGGESTION_NOT_PENDING"


def test_outdated_cannot_be_accepted_but_can_be_rejected():
    doc_id = create_doc()
    (s,) = suggest(doc_id, [item("30 days", "45 days")]).json()["suggestions"]
    edit(doc_id, 1, "30", "60")
    path = f"/documents/{doc_id}/suggestions/{s['id']}"
    assert client.post(f"{path}/accept").json()["errorCode"] == "SUGGESTION_NOT_PENDING"
    assert client.post(f"{path}/reject").json()["status"] == "rejected"


def test_unknown_suggestion_is_404():
    doc_id = create_doc()
    path = f"/documents/{doc_id}/suggestions/sug_missing"
    for r in (
        client.post(f"{path}/accept"),
        client.post(f"{path}/reject"),
        client.patch(path, json={"note": "x"}),
    ):
        assert r.status_code == 404
        assert r.json()["errorCode"] == "SUGGESTION_NOT_FOUND"


def test_suggestion_of_another_document_is_404():
    a, b = create_doc(), create_doc()
    (s,) = suggest(a, [item("30", "45")]).json()["suggestions"]
    r = client.post(f"/documents/{b}/suggestions/{s['id']}/accept")
    assert r.status_code == 404


# ---------- Staying aligned when the document changes ----------


def test_unrelated_edit_before_a_suggestion_shifts_it():
    doc_id = create_doc()
    (s,) = suggest(doc_id, [item("Delaware", "New York")]).json()["suggestions"]
    edit(doc_id, 1, "Customer", "Client Company")  # +6 code points, earlier in the text
    (moved,) = pending(doc_id)
    assert moved["start"] == s["start"] + 6
    assert moved["end"] == s["end"] + 6
    text = text_of(doc_id)
    assert text[moved["start"] : moved["end"]] == "Delaware" == moved["oldText"]


def test_edit_after_a_suggestion_does_not_move_it():
    doc_id = create_doc()
    (s,) = suggest(doc_id, [item("Customer", "Client")]).json()["suggestions"]
    edit(doc_id, 1, "Delaware", "New York")
    (same,) = pending(doc_id)
    assert (same["start"], same["end"]) == (s["start"], s["end"])


def test_overlapping_edit_makes_a_suggestion_outdated():
    doc_id = create_doc()
    suggest(doc_id, [item("within 30 days", "within 45 days")])
    edit(doc_id, 1, "30", "60")
    assert pending(doc_id) == []
    (old,) = pending(doc_id, "outdated")
    assert old["oldText"] == "within 30 days"


def test_accepting_one_suggestion_remaps_the_others():
    doc_id = create_doc()
    created = suggest(
        doc_id,
        [
            item("Customer", "Client Company"),  # +6, first in the text
            item("30", "forty-five"),  # +8
            item("Delaware", "New York"),
        ],
    ).json()["suggestions"]
    first, second, third = created
    client.post(f"/documents/{doc_id}/suggestions/{first['id']}/accept")
    rest = {s["id"]: s for s in pending(doc_id)}
    assert rest[second["id"]]["start"] == second["start"] + 6
    assert rest[third["id"]]["start"] == third["start"] + 6

    client.post(f"/documents/{doc_id}/suggestions/{second['id']}/accept")
    (last,) = pending(doc_id)
    assert last["start"] == third["start"] + 6 + 8
    client.post(f"/documents/{doc_id}/suggestions/{third['id']}/accept")
    assert text_of(doc_id) == (
        "The Client Company shall pay the fee within forty-five days. "
        "Governed by New York law."
    )


def test_code_point_positions_with_emoji():
    text = "\U0001f600 pay in 30 days"
    doc_id = create_doc(text)
    (s,) = suggest(doc_id, [item("30", "45", text=text)]).json()["suggestions"]
    assert s["start"] == 9  # the emoji counts as one
    edit(doc_id, 1, "pay", "pay all fees")
    (moved,) = pending(doc_id)
    assert text_of(doc_id)[moved["start"] : moved["end"]] == "30"


def test_document_list_counts_pending_suggestions():
    doc_id = create_doc()
    suggest(doc_id, [item("30", "45")], authorType="agent")
    suggest(doc_id, [item("Delaware", "New York")], authorType="agent")
    suggest(doc_id, [item("fee", "fees")])  # human
    summary = next(d for d in client.get("/documents").json() if d["id"] == doc_id)
    assert summary["pendingSuggestions"] == {"total": 3, "agent": 2}


# ---------- Store level ----------


def test_store_remaps_only_pending_suggestions():
    store = DocumentStore()
    doc = store.create("alpha beta gamma")
    (s,) = store.create_suggestions(doc.id, 1, [SuggestionDraft(6, 10, "BETA")])
    store.reject_suggestion(doc.id, s.id)
    store.apply(doc.id, 1, [Change(TextTarget("alpha"), "a")])
    (rejected,) = store.list_suggestions(doc.id, "rejected")
    assert (rejected.start, rejected.end) == (6, 10)  # frozen when resolved


def test_store_failed_apply_leaves_suggestions_alone():
    store = DocumentStore()
    doc = store.create("alpha beta gamma")
    store.create_suggestions(doc.id, 1, [SuggestionDraft(6, 10, "BETA")])
    with pytest.raises(InvalidRangeError):
        store.apply(doc.id, 1, [Change(RangeTarget(0, 999), "x")])
    (s,) = store.list_suggestions(doc.id)
    assert (s.start, s.end, s.status) == (6, 10, "pending")


# ---------- The pure remap function: boundary rules ----------


def applied(start: int, end: int, replacement: str) -> AppliedChange:
    """A single change at [start, end) of the old text (the only change in its batch)."""
    return AppliedChange(
        index=0,
        start=start,
        end=end,
        new_start=start,
        new_end=start + len(replacement),
        old_text="",
        new_text=replacement,
    )


CHANGE = applied(10, 20, "abc")  # replaces 10 code points with 3: delta -7


@pytest.mark.parametrize(
    "suggestion, expected",
    [
        ((0, 5), (0, 5)),  # entirely before
        ((0, 10), (0, 10)),  # ends where the change starts: touching, not overlap
        ((20, 25), (13, 18)),  # starts where the change ends: touching, shifts
        ((30, 40), (23, 33)),  # entirely after: shifts by the delta
        ((10, 10), (10, 10)),  # insertion at the change's start: stays before
        ((20, 20), (13, 13)),  # insertion at the change's end: stays after
        ((5, 15), None),  # overlaps the start
        ((15, 25), None),  # overlaps the end
        ((12, 18), None),  # inside
        ((5, 25), None),  # covers it
        ((10, 20), None),  # the same range
        ((15, 15), None),  # insertion strictly inside the changed range
    ],
)
def test_remap_against_a_replacement(suggestion, expected):
    assert remap_range(*suggestion, [CHANGE]) == expected


INSERT = applied(10, 10, "xyz")  # pure insertion at 10: delta +3


@pytest.mark.parametrize(
    "suggestion, expected",
    [
        ((0, 10), (0, 10)),  # ends at the insertion point: before
        ((10, 15), (13, 18)),  # starts at the insertion point: text moves right
        (
            (10, 10),
            (10, 10),
        ),  # insertion at the same point: "at start" wins, stays before
        ((5, 15), None),  # the change inserts strictly inside the suggested range
    ],
)
def test_remap_against_an_insertion(suggestion, expected):
    assert remap_range(*suggestion, [INSERT]) == expected


def test_remap_accumulates_deltas_of_every_earlier_change():
    changes = [applied(0, 2, "four"), AppliedChange(1, 5, 6, 7, 7, "x", "")]  # +2, -1
    assert remap_range(10, 12, changes) == (11, 13)
    assert remap_range(3, 4, changes) == (5, 6)  # between them: only the first counts


def test_remap_with_no_changes_is_identity():
    assert remap_range(4, 9, []) == (4, 9)


@pytest.mark.parametrize(
    "a, b, expected",
    [
        ((0, 5), (5, 9), False),  # touching
        ((0, 5), (4, 9), True),
        ((3, 3), (3, 3), True),  # two insertions at one point
        ((3, 3), (0, 5), True),  # insertion strictly inside
        ((0, 3), (3, 3), False),  # insertion at the end
        ((3, 3), (3, 8), False),  # insertion at the start
    ],
)
def test_spans_overlap(a, b, expected):
    assert spans_overlap(*a, *b) is expected
    assert spans_overlap(*b, *a) is expected
