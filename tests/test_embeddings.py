import pytest

np = pytest.importorskip("numpy")  # requirements-eval.txt

from app.eval.embeddings import (
    ChunkEmbeddingRetriever,
    LocalEmbedder,
    passage_text,
)
from app.eval.retrieval import Case, clause_chunker

TOPICS = ("audit", "insurance", "law")


def fake_embed(texts):
    """One dimension per topic word; unit length, like a real model's output."""
    rows = []
    for text in texts:
        v = np.array([text.lower().count(t) for t in TOPICS], dtype=np.float32) + 1e-3
        rows.append(v / np.linalg.norm(v))
    return np.array(rows)


DOC = (
    "The laws of Delaware govern. The law applies. "
    "Each party may audit the books. Audit once a year. "
    "Carry insurance. Insurance is required."
)


def retriever(texts, **options):
    calls = []

    def queries(texts):
        calls.append(list(texts))
        return fake_embed(texts)

    return ChunkEmbeddingRetriever(texts, fake_embed, queries, **options), calls


def test_ranks_the_asked_contracts_chunks_by_meaning():
    retrieve, _ = retriever(
        {"doc.txt": DOC, "other.txt": "audit audit"}, size=50, overlap=0
    )
    spans = retrieve(Case("doc.txt", "Audit Rights", "Can they audit us?", ()))

    texts = [DOC[s:e] for s, e in spans]
    assert texts[0] == "Each party may audit the books. Audit once a year."
    assert len(spans) == 3  # every chunk of doc.txt, none of other.txt
    assert all(e <= len(DOC) for _, e in spans)


def test_embeds_each_distinct_question_once():
    retrieve, calls = retriever({"doc.txt": DOC}, size=50, overlap=0)
    question = Case("doc.txt", "Audit Rights", "audit?", ())
    retrieve(question)
    retrieve(question)
    assert calls == [["audit?"]]


def test_contract_with_no_text_returns_nothing():
    retrieve, _ = retriever({"doc.txt": DOC, "empty.txt": "   "})
    assert retrieve(Case("empty.txt", "Audit Rights", "audit?", ())) == []


def test_passage_text_collapses_layout_whitespace():
    assert passage_text("  Section 1.\n\n   Term      of   five years ") == (
        "Section 1. Term of five years"
    )


def test_cache_key_changes_with_model_and_with_any_passage(tmp_path):
    embedder = LocalEmbedder.__new__(LocalEmbedder)  # skip loading a real model
    embedder.name, embedder.cache_dir = "org/model-a", tmp_path

    a = embedder._cache_path(["one", "two"])
    assert a.parent == tmp_path and a.name.startswith("embeddings-org--model-a-")
    assert embedder._cache_path(["one", "two"]) == a
    assert embedder._cache_path(["one", "two!"]) != a
    assert embedder._cache_path(["onetwo"]) != embedder._cache_path(["one", "two"])

    embedder.name = "org/model-b"
    assert embedder._cache_path(["one", "two"]) != a


def test_embeds_the_contract_and_heading_with_context():
    embedded = []

    def passages(texts):
        embedded.extend(texts)
        return fake_embed(texts)

    text = "".join(
        f"{n}. {title}\n\n" + "Either party may audit the other's books. " * 4 + "\n\n"
        for n, title in ((1, "AUDIT"), (2, "TERM"), (3, "NOTICES"))
    )
    ChunkEmbeddingRetriever(
        {"Acme_Supply.txt": text},
        passages,
        fake_embed,
        chunker=clause_chunker(),
        context=True,
    )
    assert [t.split("\n")[0] for t in embedded] == [
        "Acme Supply > 1. AUDIT",
        "Acme Supply > 2. TERM",
        "Acme Supply > 3. NOTICES",
    ]


def test_scores_give_every_chunk_its_similarity():
    retrieve, _ = retriever({"doc.txt": DOC}, size=50, overlap=0)
    question = Case("doc.txt", "Audit Rights", "audit?", ())
    scores = retrieve.scores(question)
    assert sorted(scores, key=lambda s: -scores[s]) == retrieve(question)
    assert all(-1.0 <= v <= 1.0 for v in scores.values())
