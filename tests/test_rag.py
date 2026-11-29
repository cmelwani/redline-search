import json
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")  # requirements-rag.txt

import anthropic
import httpx2
from fastapi.testclient import TestClient

from app.core.chunks import Chunk
from app.errors import RagUnavailableError
from app.main import app
from app.rag.answer import (
    MODEL,
    SCHEMA,
    AnswerError,
    answer_question,
    place_quote,
    prompt,
)
from app.rag.passages import Passage, PassageIndex
from app.rag.service import AskService, get_ask_service
from app.rag.text import keywords, searchable_text
from app.rag.vectors import SentenceEmbedder, VectorCache
from app.store import DocumentStore, store

TOPICS = ("audit", "insurance", "law", "notice")


def fake_embed(texts):
    """One dimension per topic word; unit length, like a real model's output."""
    rows = []
    for text in texts:
        v = np.array([text.lower().count(t) for t in TOPICS], dtype=np.float32) + 1e-3
        rows.append(v / np.linalg.norm(v))
    return np.array(rows)


class CountingEmbed:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        return fake_embed(texts)


CONTRACT = (
    "SUPPLY AGREEMENT\n\n"
    "1. AUDIT RIGHTS\n\n"
    + "The Buyer may audit the Supplier's books once a year. " * 4
    + "\n\n2. INSURANCE\n\n"
    + "The Supplier shall carry product liability insurance. " * 4
    + "\n\n3. GOVERNING LAW\n\n"
    + "This Agreement is governed by the law of Delaware. " * 4
    + "\n\n4. NOTICES\n\n"
    + "Every notice must be in writing and sent by mail. " * 4
)


def index_of(docs, **options):
    embed = CountingEmbed()
    index = PassageIndex(embed, fake_embed, **options)
    index.sync(docs)
    return index, embed


# ---------- Search text ----------


def test_searchable_text_has_a_title_and_heading_line():
    text = "12.  Governing   Law.\n\nNew York law applies."
    chunk = Chunk(0, len(text), "12. Governing Law.")
    assert searchable_text("Acme Supply", text, chunk) == (
        "Acme Supply > 12. Governing Law.\n12. Governing Law. New York law applies."
    )
    assert searchable_text("Acme", text, Chunk(0, 5, "")).startswith("Acme\n")


def test_keywords_drop_filler():
    assert keywords("What insurance does the other party have?") == [
        "insurance",
        "other",
        "party",
    ]


# ---------- Passage index ----------


def test_search_ranks_the_clause_that_answers_first():
    index, _ = index_of({"doc": ("Supply", CONTRACT, 1)})
    passages = index.search("doc", "Do they need insurance?", limit=2)
    assert passages[0].heading == "2. INSURANCE"
    assert passages[0].text == CONTRACT[passages[0].start : passages[0].end]
    assert passages[0].score == pytest.approx(1.0)  # best on both measures
    assert len(passages) == 2


def test_embeddings_are_computed_once_and_only_for_searched_documents():
    other = CONTRACT.replace("Delaware", "Texas")
    index, embed = index_of({"a": ("A", CONTRACT, 1), "b": ("B", other, 1)})
    index.search("a", "audit?")
    index.search("a", "insurance?")
    assert len(embed.calls) == 1  # document a only, once
    assert all(t.startswith("A") for t in embed.calls[0])


def test_sync_reindexes_only_documents_that_changed():
    index, embed = index_of({"a": ("A", CONTRACT, 1), "b": ("B", CONTRACT, 1)})
    index.search("a", "audit?")
    index.search("b", "audit?")
    edited = CONTRACT.replace("Delaware", "New York")
    index.sync({"a": ("A", edited, 2), "b": ("B", CONTRACT, 1)})

    assert index.version("a") == 2 and index.version("b") == 1
    index.search("b", "audit?")
    assert len(embed.calls) == 2  # b unchanged: no new embedding
    law = index.search("a", "Which law applies?", limit=1)[0]
    assert "New York" in law.text
    assert len(embed.calls) == 3


def test_sync_drops_deleted_documents_and_their_keyword_counts():
    index, _ = index_of({"a": ("A", CONTRACT, 1), "b": ("B", "Only audit here.", 1)})
    idf_with_b = index._words.idf("audit")
    index.sync({"a": ("A", CONTRACT, 1)})
    assert index.version("b") is None
    with pytest.raises(KeyError):
        index.search("b", "audit?")
    assert index._words.idf("audit") != idf_with_b


def test_keyword_weight_lets_a_rare_exact_word_win():
    text = (
        "1. TERM\n\n"
        + "This license is perpetual and lasts forever. " * 3
        + "\n\n2. FEES\n\n"
        + "Fees are due monthly by invoice. " * 3
        + "\n\n3. DELIVERY\n\n"
        + "Goods ship by truck within ten days. " * 3
    )
    question = "Is the license perpetual?"
    # The fake embedder knows none of these words: meaning can't separate them.
    no_keywords, _ = index_of({"d": ("D", text, 1)}, keyword_weight=0.0)
    with_keywords, _ = index_of({"d": ("D", text, 1)}, keyword_weight=0.2)
    assert with_keywords.search("d", question, limit=1)[0].heading == "1. TERM"
    scores = {p.score for p in no_keywords.search("d", question)}
    assert scores == {0.0}  # all equal: keywords were the only signal


def test_empty_document_has_no_passages():
    index, _ = index_of({"e": ("E", "   ", 1)})
    assert index.search("e", "anything?") == []


def test_keyword_weight_must_be_a_share():
    with pytest.raises(ValueError):
        PassageIndex(fake_embed, fake_embed, keyword_weight=1.5)


# ---------- Vector cache ----------


def test_vector_cache_round_trips(tmp_path):
    cache = VectorCache(tmp_path / "v.sqlite")
    cache.put({"a": np.array([0.5, 0.25], dtype=np.float32)})
    found = cache.get(["a", "missing"])
    assert list(found) == ["a"]
    assert found["a"].tolist() == [0.5, 0.25]


def test_embedder_only_encodes_texts_it_has_not_seen(tmp_path):
    embedder = SentenceEmbedder.__new__(SentenceEmbedder)  # skip loading a model
    embedder.name, embedder.passage_prefix, embedder.batch_size = "m", "", 64
    embedder.cache = VectorCache(tmp_path / "v.sqlite")
    encoded = []

    def encode(texts, **_):
        encoded.extend(texts)
        return fake_embed(texts)

    embedder.model = SimpleNamespace(encode=encode)
    first = embedder.passages(["audit", "insurance"])
    second = embedder.passages(["insurance", "law"])
    assert encoded == ["audit", "insurance", "law"]
    assert np.allclose(first[1], second[0])


# ---------- Quotes ----------


def passage(text: str, start: int = 100, heading: str = "1. TERM") -> Passage:
    return Passage(start, start + len(text), heading, text, 1.0)


def test_place_quote_tolerates_whitespace_and_quote_styles():
    p = passage("The   term is\nfive “Years” from the date.")
    assert place_quote('term is five "Years"', p) == (106, 126)
    assert place_quote("term  is", p) == (106, 113)


def test_place_quote_rejects_text_not_in_the_passage():
    p = passage("The term is five years.")
    assert place_quote("The term is ten years.", p) is None
    assert place_quote("   ", p) is None


# ---------- Answer step ----------


class FakeClient:
    def __init__(self, reply=None, stop_reason="end_turn", raw=None, error=None):
        self.requests = []
        self.reply, self.stop_reason, self.raw, self.error = (
            reply,
            stop_reason,
            raw,
            error,
        )
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        text = self.raw if self.raw is not None else json.dumps(self.reply)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=1200, output_tokens=80),
            model=MODEL,
        )


PASSAGES = [
    passage("The Supplier shall carry product liability insurance.", 0, "2. INSURANCE"),
    passage("Every notice must be in writing.", 60, "4. NOTICES"),
]


def test_answer_places_real_quotes_and_drops_invented_ones():
    client = FakeClient(
        {
            "coverage": "answered",
            "answer": "Yes: product liability insurance.",
            "citations": [
                {"passage": 1, "quote": "carry product liability insurance"},
                {"passage": 2, "quote": "carry product liability insurance"},
                {"passage": 7, "quote": "anything"},
                {"passage": 1, "quote": "carry fire insurance"},
            ],
        }
    )
    answer = answer_question(client, "Supply", "Insurance?", PASSAGES)

    assert answer.found and answer.text == "Yes: product liability insurance."
    (c,) = answer.citations
    assert (c.passage, c.heading, c.quote) == (
        1,
        "2. INSURANCE",
        "carry product liability insurance",
    )
    assert PASSAGES[0].text[c.start : c.end] == c.quote  # passage starts at 0
    assert len(answer.dropped_quotes) == 3
    assert (answer.input_tokens, answer.output_tokens) == (1200, 80)


def test_answer_request_uses_the_model_schema_and_fallback():
    client = FakeClient(
        {"coverage": "not_covered", "answer": "Not covered.", "citations": []}
    )
    answer_question(client, "Supply", "Audit?", PASSAGES, model="claude-sonnet-5-5")
    (request,) = client.requests
    assert request["model"] == "claude-sonnet-5-5"
    assert request["output_config"]["format"] == {
        "type": "json_schema",
        "schema": SCHEMA,
    }
    assert request["fallbacks"] == "default"
    assert request["betas"] == ["server-side-fallback-2026-07-01"]
    content = request["messages"][0]["content"]
    assert content == prompt("Supply", "Audit?", PASSAGES)
    assert '<passage number="2" section="4. NOTICES">' in content


@pytest.mark.parametrize(
    "client",
    [
        FakeClient(stop_reason="refusal", raw=""),
        FakeClient(stop_reason="max_tokens", raw='{"found": tr'),
        FakeClient(raw="not json"),
    ],
)
def test_unusable_replies_raise(client):
    with pytest.raises(AnswerError):
        answer_question(client, "Supply", "Insurance?", PASSAGES)


# ---------- Service and endpoint ----------


def service(client, documents=None):
    index = PassageIndex(fake_embed, fake_embed)
    return AskService(index, client, documents=documents or DocumentStore())


def test_service_answers_from_the_latest_version():
    documents = DocumentStore()
    doc = documents.create(CONTRACT)
    client = FakeClient(
        {
            "coverage": "answered",
            "answer": "Delaware law.",
            "citations": [{"passage": 1, "quote": "governed by the law of Delaware"}],
        }
    )
    ask = service(client, documents)

    first = ask.ask(doc.id, "Which law applies?")
    (c,) = first.answer.citations
    assert first.version == 1
    assert CONTRACT[c.start : c.end] == "governed by the law of Delaware"

    from app.core.changes import Change, TextTarget

    documents.apply(
        doc.id, 1, [Change(TextTarget("Delaware", occurrence="all"), "Ohio")]
    )
    client.reply["citations"][0]["quote"] = "governed by the law of Ohio"
    second = ask.ask(doc.id, "Which law applies?")
    assert second.version == 2
    assert second.answer.citations[0].quote == "governed by the law of Ohio"


def auth_error() -> anthropic.AuthenticationError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.AuthenticationError(
        "invalid x-api-key", response=httpx2.Response(401, request=request), body=None
    )


@pytest.fixture
def api():
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def create(api, text=CONTRACT) -> dict:
    return api.post("/documents", json={"text": text}).json()


def test_ask_endpoint_returns_answer_citations_and_passages(api):
    fake = FakeClient(
        {
            "coverage": "answered",
            "answer": "Once a year.",
            "citations": [
                {"passage": 1, "quote": "audit the Supplier's books once a year"}
            ],
        }
    )
    app.dependency_overrides[get_ask_service] = lambda: service(fake, store)
    doc = create(api)

    r = api.post(f"/documents/{doc['id']}/ask", json={"question": "Can they audit us?"})

    assert r.status_code == 200
    body = r.json()
    assert body["documentId"] == doc["id"] and body["version"] == 1
    assert body["found"] is True and body["answer"] == "Once a year."
    (c,) = body["citations"]
    assert doc["text"][c["start"] : c["end"]] == c["quote"]
    assert c["heading"] == "1. AUDIT RIGHTS"
    assert body["passages"][0]["number"] == 1
    assert body["model"] == MODEL


def test_ask_errors(api):
    fake = FakeClient({"coverage": "not_covered", "answer": "", "citations": []})
    app.dependency_overrides[get_ask_service] = lambda: service(fake, store)
    doc = create(api)
    ask = f"/documents/{doc['id']}/ask"

    assert api.post("/documents/nope/ask", json={"question": "x"}).status_code == 404
    blank = api.post(ask, json={"question": "   "})
    assert (blank.status_code, blank.json()["errorCode"]) == (400, "INVALID_PAYLOAD")
    assert api.post(ask, json={"question": ""}).status_code == 400
    assert api.post(ask, json={"q": "x"}).status_code == 400

    fake.error = auth_error()
    r = api.post(ask, json={"question": "Audit?"})
    assert (r.status_code, r.json()["errorCode"]) == (503, "RAG_UNAVAILABLE")

    fake.error = TypeError(
        "Could not resolve authentication method. Expected one of api_key"
    )
    r = api.post(ask, json={"question": "Audit?"})
    assert (r.status_code, r.json()["errorCode"]) == (503, "RAG_UNAVAILABLE")

    fake.error, fake.stop_reason, fake.raw = None, "refusal", ""
    r = api.post(ask, json={"question": "Audit?"})
    assert (r.status_code, r.json()["errorCode"]) == (502, "ANSWER_FAILED")


def test_ask_without_rag_installed_is_503(api):
    def unavailable():
        raise RagUnavailableError("Question answering needs requirements-rag.txt")

    app.dependency_overrides[get_ask_service] = unavailable
    doc = create(api)
    r = api.post(f"/documents/{doc['id']}/ask", json={"question": "Audit?"})
    assert (r.status_code, r.json()["errorCode"]) == (503, "RAG_UNAVAILABLE")


def test_default_model_is_haiku_without_server_fallback():
    client = FakeClient(
        {"coverage": "not_covered", "answer": "Not covered.", "citations": []}
    )
    answer_question(client, "Supply", "Audit?", PASSAGES)
    (request,) = client.requests
    assert request["model"] == MODEL == "claude-haiku-5-5"
    assert "fallbacks" not in request


def test_models_without_server_fallback_are_not_sent_it():
    client = FakeClient(
        {"coverage": "not_covered", "answer": "Not covered.", "citations": []}
    )
    answer_question(client, "Supply", "Audit?", PASSAGES, model="claude-haiku-5-5")
    (request,) = client.requests
    assert request["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in request and "betas" not in request


def test_coverage_states_and_found():
    related = FakeClient(
        {
            "answer": "The passages don't address it; they only cover notices.",
            "coverage": "related",
            "citations": [{"passage": 2, "quote": "Every notice must be in writing."}],
        }
    )
    answer = answer_question(related, "Supply", "Governing law?", PASSAGES)
    assert answer.coverage == "related" and not answer.found
    assert len(answer.citations) == 1

    unknown = FakeClient({"answer": "?", "coverage": "maybe", "citations": []})
    with pytest.raises(AnswerError):
        answer_question(unknown, "Supply", "Governing law?", PASSAGES)


def test_ask_endpoint_returns_coverage(api):
    fake = FakeClient(
        {"answer": "Not covered.", "coverage": "not_covered", "citations": []}
    )
    app.dependency_overrides[get_ask_service] = lambda: service(fake, store)
    doc = create(api)
    body = api.post(f"/documents/{doc['id']}/ask", json={"question": "Pets?"}).json()
    assert (body["coverage"], body["found"], body["citations"]) == (
        "not_covered",
        False,
        [],
    )
