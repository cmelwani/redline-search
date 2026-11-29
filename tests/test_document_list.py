from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.changes import Change, TextTarget
from app.main import UI_MOUNTED, app
from app.store import TITLE_MAX_CHARS, DocumentStore, readable_title, title_of
from app.ui import mount_ui

client = TestClient(app)

MSA = "\n  MASTER SERVICES AGREEMENT  \n\nCustomer shall pay within 30 days."


# ---------- title_of ----------


def test_title_is_first_non_empty_line_trimmed():
    assert title_of(MSA) == "Master Services Agreement"


def test_all_capitals_title_reads_as_title_case():
    assert readable_title("MASTER SERVICES AGREEMENT") == "Master Services Agreement"
    assert readable_title("STATEMENT OF WORK NO. 1") == "Statement of Work No. 1"
    assert (
        readable_title("MUTUAL NON-DISCLOSURE AGREEMENT")
        == "Mutual Non-Disclosure Agreement"
    )


def test_acronyms_keep_their_usual_spelling():
    assert (
        readable_title("SAAS SUBSCRIPTION AGREEMENT") == "SaaS Subscription Agreement"
    )
    assert (
        readable_title("NDA BETWEEN ACME LLC AND GLOBEX")
        == "NDA Between Acme LLC and Globex"
    )


def test_small_word_first_or_last_is_capitalized():
    assert readable_title("THE TERMS OF USE TO") == "The Terms of Use To"


def test_mixed_case_title_is_left_alone():
    assert readable_title("Lease – 42 Main St") == "Lease – 42 Main St"
    assert readable_title("2026") == "2026"  # no letters at all


def test_contract_text_is_not_changed():
    store = DocumentStore()
    text = "SAAS SUBSCRIPTION AGREEMENT\n\nBody."
    doc = store.create(text)
    assert store.get(doc.id).text == text
    assert store.list_summaries()[0].title == "SaaS Subscription Agreement"


def test_long_title_is_cut_with_ellipsis():
    title = title_of("x" * 200)
    assert len(title) == TITLE_MAX_CHARS
    assert title.endswith("…")


def test_blank_text_is_untitled():
    assert title_of("") == "Untitled"
    assert title_of(" \n\t\n") == "Untitled"


# ---------- title_of: filed contracts (made-up text in the shape of SEC exhibits) ----------


def test_title_after_exhibit_label_and_notice():
    text = (
        "Exhibit 10.2\n"
        "[***] Certain information has been omitted from this exhibit.\n"
        "Execution Version\n"
        "SUPPLY AGREEMENT\n"
        "This Supply Agreement is made between Acme and Globex."
    )
    assert title_of(text) == "Supply Agreement"


def test_title_run_into_the_first_sentence_is_cut_out():
    text = (
        'Exhibit 10.4 CONSULTING AGREEMENT This Consulting Agreement ("Agreement") ...'
    )
    assert title_of(text) == "Consulting Agreement"
    text = 'THIS DISTRIBUTOR AGREEMENT (the "Agreement") is made as of May 1, 2001.'
    assert title_of(text) == "Distributor Agreement"


def test_title_among_centered_pieces_on_one_line():
    text = "1        Exhibit 10.5\n           ACME INC.       LICENSE AND HOSTING AGREEMENT"
    assert title_of(text) == "License and Hosting Agreement"


def test_title_must_end_with_the_kind_of_document():
    # "Agreement Number ..." is a reference, not a title; a numbered title is fine.
    text = "Agreement Number 12965\nWIRELESS CONTENT LICENSE AGREEMENT\nBody."
    assert title_of(text) == "Wireless Content License Agreement"
    assert title_of("STATEMENT OF WORK NO. 3\nBody.") == "Statement of Work No. 3"
    assert (
        title_of("AGREEMENT AND PLAN OF MERGER\nBody.")
        == "Agreement and Plan of Merger"
    )


def test_prose_mentioning_an_agreement_is_not_a_title():
    text = "SCHEDULE OF FEES\nparties to the services agreement\nBody."
    assert title_of(text) == "Schedule of Fees"  # the heading fallback


def test_heading_fallback_skips_page_numbers_sources_and_notices():
    text = (
        "Portions of this document have been omitted and filed separately.\n"
        "2\n"
        "Source: ACME CORP, 10-K, 1/2/2020\n"
        "PROVISION OF SERVICES 2.1 Services. Provider shall provide the services."
    )
    assert title_of(text) == "Provision of Services"


def test_only_the_opening_lines_are_searched():
    text = "\n".join(f"{i}" for i in range(1, 60)) + "\nLATE AGREEMENT\n"
    assert title_of(text) == "1"  # nothing usable in the first 40 lines: first line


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
    assert s.title == "Master Services Agreement"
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
        "title": "Master Services Agreement",
        "length": len(MSA),
        "createdAt": created["createdAt"],
        "updatedAt": created["updatedAt"],
        "lastChange": None,
        "pendingSuggestions": {"total": 0, "agent": 0},
    }
    assert "text" not in item


def test_list_documents_after_a_change():
    created = client.post("/documents", json={"text": MSA}).json()
    changed = client.post(
        f"/documents/{created['id']}/changes",
        json={
            "baseVersion": 1,
            "author": "Reviewer",
            "authorType": "human",
            "reason": "45-day terms",
            "changes": [{"target": {"text": "30 days"}, "replacement": "45 days"}],
        },
    ).json()
    items = client.get("/documents").json()
    assert items[0]["id"] == created["id"]  # just updated, so first
    assert items[0]["version"] == 2
    assert items[0]["lastChange"] == {
        "version": 2,
        "author": "Reviewer",
        "authorType": "human",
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
