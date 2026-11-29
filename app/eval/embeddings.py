"""Chunk search by meaning: embeddings instead of words.

An embedding model turns a piece of text into a list of numbers (a vector)
so that texts with similar meanings get similar vectors. "Who owns the IP?"
and "all inventions shall vest in the Company" share no words but should
land close together.

Kept apart from retrieval.py because it needs numpy and sentence-transformers
(requirements-eval.txt), which the app itself does not.
"""

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import numpy as np

from app.core.chunks import DEFAULT_OVERLAP, DEFAULT_SIZE
from app.eval.retrieval import (
    DEFAULT_KEYWORD_WEIGHT,
    BlendRetriever,
    Case,
    ChunkBM25Retriever,
    Chunker,
    Span,
    chunk_contracts,
    clause_chunker,
    fixed_chunker,
)

# The default: ModernBERT fine-tuned on synthetic legal question/passage pairs
# (court opinions rather than contracts). Apache 2.0, about 600 MB, and it loads
# without running any code from its repository (standard ModernBERT, weights in
# safetensors). Best embedding model on the retrieval test; it needs no prefixes.
MODEL = "AdamLucek/ModernBERT-embed-base-legal-MRL"
QUERY_PREFIX = ""
PASSAGE_PREFIX = ""

# (model, question prefix, passage prefix): models the retrieval test compares
# with MODEL.
OTHER_MODELS = {
    # The first default: small and fast, but well behind on legal text.
    "small": (
        "BAAI/bge-small-en-v1.5",
        "Represent this sentence for searching relevant passages: ",
        "",
    ),
    # The general-purpose model MODEL was fine-tuned from: same size and design,
    # so comparing the two shows what the legal training adds. Apache 2.0.
    "general": (
        "nomic-ai/modernbert-embed-base",
        "search_query: ",
        "search_document: ",
    ),
}

# texts -> one unit-length vector per text (rows), as a float32 array
Embed = Callable[[Sequence[str]], np.ndarray]


class LocalEmbedder:
    """A sentence-transformers model, with passage vectors cached on disk.

    Embedding all ~9,000 chunks of the corpus takes a minute or two; the cache
    makes every later run instant. The cache key covers the model name and
    every passage text, so changing the chunker re-embeds automatically.
    """

    def __init__(
        self,
        model: str = MODEL,
        cache_dir: Path | None = None,
        query_prefix: str = QUERY_PREFIX,
        passage_prefix: str = PASSAGE_PREFIX,
    ) -> None:
        from sentence_transformers import SentenceTransformer  # slow import

        self.name = model
        self.cache_dir = cache_dir
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self.model = SentenceTransformer(model)

    def passages(self, texts: Sequence[str]) -> np.ndarray:
        texts = [self.passage_prefix + t for t in texts]
        path = self._cache_path(texts)
        if path is not None and path.exists():
            return np.load(path)
        vectors = self._encode(texts, show_progress=True)
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(path, vectors)
        return vectors

    def queries(self, texts: Sequence[str]) -> np.ndarray:
        return self._encode([self.query_prefix + t for t in texts], show_progress=False)

    def _encode(self, texts: Sequence[str], show_progress: bool) -> np.ndarray:
        vectors = self.model.encode(
            list(texts),
            batch_size=64,
            normalize_embeddings=True,
            show_progress_bar=show_progress,
            convert_to_numpy=True,
        )
        return vectors.astype(np.float32)

    def _cache_path(self, texts: Sequence[str]) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(self.name.encode())
        for text in texts:
            digest.update(b"\0" + text.encode())
        slug = self.name.replace("/", "--")
        return self.cache_dir / f"embeddings-{slug}-{digest.hexdigest()[:16]}.npy"


def passage_text(text: str) -> str:
    """A chunk's text with runs of whitespace collapsed (see searchable_text).

    CUAD files are full of layout spaces from their PDFs; they carry no meaning.
    """
    return " ".join(text.split())


class ChunkEmbeddingRetriever:
    """The same chunks as ChunkBM25Retriever, ranked by meaning instead of words.

    Takes the same `chunker` and `context` options, so the two can be compared
    and fused on identical chunks.

    Score = cosine similarity between the question's vector and each chunk's
    vector (both unit length, so a dot product). Only the chunks of the
    contract being asked about are ranked. Every chunk is returned, best first.
    """

    def __init__(
        self,
        texts: Mapping[str, str],
        embed_passages: Embed,
        embed_queries: Embed,
        size: int = DEFAULT_SIZE,
        overlap: int = DEFAULT_OVERLAP,
        chunker: Chunker | None = None,
        context: bool = False,
    ) -> None:
        self.embed_queries = embed_queries
        chunker = chunker or fixed_chunker(size, overlap)
        self.spans, chunks_of, passages = chunk_contracts(texts, chunker, context)
        self.chunks_of = {
            doc_id: np.array(ids, dtype=np.int64) for doc_id, ids in chunks_of.items()
        }
        self.vectors = embed_passages(passages) if passages else np.zeros((0, 1))
        self._questions: dict[str, np.ndarray] = {}

    def __call__(self, case: Case) -> list[Span]:
        ids = self.chunks_of[case.doc_id]
        if len(ids) == 0:
            return []
        scores = self._scores(case, ids)
        order = np.argsort(-scores, kind="stable")  # ties: earlier chunk first
        return [self.spans[i] for i in ids[order]]

    def scores(self, case: Case) -> dict[Span, float]:
        """Cosine similarity of every chunk of the contract to the question."""
        ids = self.chunks_of[case.doc_id]
        if len(ids) == 0:
            return {}
        return {self.spans[i]: float(s) for i, s in zip(ids, self._scores(case, ids))}

    def _scores(self, case: Case, ids: np.ndarray) -> np.ndarray:
        return self.vectors[ids] @ self._question_vector(case.question)

    def _question_vector(self, question: str) -> np.ndarray:
        vector = self._questions.get(question)
        if vector is None:
            vector = self._questions[question] = self.embed_queries([question])[0]
        return vector


# ---------- Reranking ----------

# Small and fast (about 90 MB): reads a question and a passage together and
# scores how well the passage answers it. Trained on web search questions.
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
# Larger (about 1 GB) and trained on more varied data than web search alone;
# slower, so it is only worth it if the retrieval test says so.
STRONG_RERANK_MODEL = "BAAI/bge-reranker-base"


class LocalReranker:
    """A sentence-transformers cross-encoder, with scores cached on disk.

    Unlike an embedding model, which turns the question and each passage into
    vectors separately, a cross-encoder reads both at once, so it can notice
    whether the passage actually answers the question. That is too slow for
    every chunk, so it only re-reads the first search's top results.

    Call save() after a run to keep the scores for next time.
    """

    def __init__(
        self, model: str = RERANK_MODEL, cache_dir: Path | None = None
    ) -> None:
        from sentence_transformers import CrossEncoder  # slow import

        self.name = model
        self.model = CrossEncoder(model)
        slug = model.replace("/", "--")
        self.cache = cache_dir / f"rerank-{slug}.json" if cache_dir else None
        self._scores: dict[str, float] = {}
        if self.cache is not None and self.cache.exists():
            self._scores = json.loads(self.cache.read_text())
        self._dirty = False

    def __call__(self, question: str, passages: Sequence[str]) -> list[float]:
        keys = [self._key(question, p) for p in passages]
        missing = [i for i, key in enumerate(keys) if key not in self._scores]
        if missing:
            pairs = [(question, passages[i]) for i in missing]
            scores = self.model.predict(pairs, batch_size=32, show_progress_bar=False)
            for i, score in zip(missing, scores):
                self._scores[keys[i]] = float(score)
            self._dirty = True
        return [self._scores[key] for key in keys]

    def save(self) -> None:
        if self.cache is not None and self._dirty:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_text(json.dumps(self._scores))
            self._dirty = False

    def _key(self, question: str, passage: str) -> str:
        return hashlib.sha256(f"{question}\0{passage}".encode()).hexdigest()[:24]


# ---------- The recommended search ----------


def default_retriever(
    texts: Mapping[str, str],
    cache_dir: Path | None = None,
    keyword_weight: float = DEFAULT_KEYWORD_WEIGHT,
) -> BlendRetriever:
    """The search the retrieval test currently recommends.

    Clause chunks, each searched with its contract name and clause heading;
    ranked mostly by the legal embedding model, with BM25 keyword search as a
    small helper (`keyword_weight` of the blend) for questions that hinge on
    one exact word, such as "perpetual". No reranker: on this test the
    available ones made a strong embedding model worse.
    """
    embedder = LocalEmbedder(MODEL, cache_dir=cache_dir)
    chunker = clause_chunker()
    meaning = ChunkEmbeddingRetriever(
        texts, embedder.passages, embedder.queries, chunker=chunker, context=True
    )
    words = ChunkBM25Retriever(texts, chunker=chunker, context=True)
    return BlendRetriever([(meaning, 1 - keyword_weight), (words, keyword_weight)])
