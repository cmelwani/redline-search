from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.changes import Change, TextTarget
from app.main import UI_MOUNTED, app
from app.store import TITLE_MAX_CHARS, DocumentStore, title_of
from app.ui import mount_ui

client = TestClient(app)

MSA = "\n  MASTER SERVICES AGREEMENT  \n\nCustomer shall pay within 30 days."


# ---------- title_of ----------


def test_title_is_first_non_empty_line_trimmed():
    assert title_of(MSA) == "MASTER SERVICES AGREEMENT"


def test_long_title_is_cut_with_ellipsis():
    title = title_of("x" * 200)
    assert len(title) == TITLE_MAX_CHARS
    assert title.endswith("…")


def test_blank_text_is_untitled():
    assert title_of("") == "Untitled"
    assert title_of(" \n\t\n") == "Untitled"


# ---------- DocumentStore.list_summaries (fresh store: no other tests' docs) ----------


def test_summaries_are_newest_updated_first():
    store = DocumentStore()
    a = store.create("A")
    b = store.create("B")
    assert [s.id for s in store.list_summaries()] == [b.id, a.id]

    store.apply(a.id, 1, [Change(TextTarget("A"), "AA")])
    assert [s.id for s in store.list_summaries()] == [a.id, b.id]


def test_summary_fields():
    store = DocumentStore()
    doc = store.create(MSA)
    (s,) = store.list_summaries()
    assert s.id == doc.id
    assert s.version == 1
    assert s.title == "MASTER SERVICES AGREEMENT"
    assert s.length == len(MSA)
    assert s.last_change is None  # version 1 has no change to show


def test_length_counts_code_points():
    store = DocumentStore()
    store.create("café \U0001f600")  # the emoji is 1 code point, 2 UTF-16 units
    assert store.list_summaries()[0].length == 6


def test_last_change_is_latest_history_entry():
    store = DocumentStore()
    doc = store.create("pay in 30 days, then 30 more")
    store.apply(
        doc.id,
        1,
        [Change(TextTarget("30", occurrence="all"), "45")],
        author="redline-agent",
        reason="Playbook",
    )
    last = store.list_summaries()[0].last_change
    assert last is not None
    assert (last.version, last.author, last.reason) == (2, "redline-agent", "Playbook")
    assert len(last.changes) == 2


# ---------- GET /documents ----------


def test_list_documents_route_shape():
    created = client.post("/documents", json={"text": MSA}).json()
    r = client.get("/documents")
    assert r.status_code == 200
    item = next(d for d in r.json() if d["id"] == created["id"])
    assert item == {
        "id": created["id"],
        "version": 1,
        "title": "MASTER SERVICES AGREEMENT",
        "length": len(MSA),
        "createdAt": created["createdAt"],
        "updatedAt": created["updatedAt"],
        "lastChange": None,
    }
    assert "text" not in item


def test_list_documents_after_a_change():
    created = client.post("/documents", json={"text": MSA}).json()
    changed = client.post(
        f"/documents/{created['id']}/changes",
        json={
            "baseVersion": 1,
            "author": "redline-agent",
            "authorType": "agent",
            "reason": "45-day terms",
            "changes": [{"target": {"text": "30 days"}, "replacement": "45 days"}],
        },
    ).json()
    items = client.get("/documents").json()
    assert items[0]["id"] == created["id"]  # just updated, so first
    assert items[0]["version"] == 2
    assert items[0]["lastChange"] == {
        "version": 2,
        "author": "redline-agent",
        "authorType": "agent",
        "reason": "45-day terms",
        "createdAt": changed["updatedAt"],
        "changeCount": 1,
    }


# ---------- Serving the UI ----------


def test_root_redirects_to_ui_or_docs():
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"] == ("/ui/" if UI_MOUNTED else "/docs")


def test_ui_not_mounted_without_a_build(tmp_path):
    assert mount_ui(FastAPI(), tmp_path / "missing") is False


def make_ui_client(tmp_path) -> TestClient:
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('hi')")
    ui_app = FastAPI()
    assert mount_ui(ui_app, tmp_path) is True
    return TestClient(ui_app)


def test_ui_serves_index_and_assets(tmp_path):
    ui = make_ui_client(tmp_path)
    assert "id=root" in ui.get("/ui/").text
    assert ui.get("/ui/assets/app.js").text == "console.log('hi')"


def test_ui_deep_link_falls_back_to_index(tmp_path):
    ui = make_ui_client(tmp_path)
    r = ui.get("/ui/documents/doc_1")
    assert r.status_code == 200
    assert "id=root" in r.text


def test_ui_missing_file_is_still_404(tmp_path):
    ui = make_ui_client(tmp_path)
    assert ui.get("/ui/assets/missing.js").status_code == 404
