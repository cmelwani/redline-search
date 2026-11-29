"""Find the passages of a document most likely to answer a question.

Every document is cut into clause chunks (app/core/chunks.py). Each chunk is
searched as "<document title> > <clause heading>" plus its text, so a chunk
that only says "the Company shall..." still says which contract and clause it
belongs to. A question is answered from one document's chunks, ranked by:

    0.8 x meaning (embedding similarity) + 0.2 x keywords (BM25)

each rescaled to 0..1 for that question, so keyword search only gets a small
say: enough to lift a chunk with a rare exact word ("perpetual"), not to
reshuffle the rest. These settings won on the retrieval test.

The index follows the document store: sync() is given every document's
current text and version, and re-chunks only documents that changed. Keyword
statistics cover every document (cheap); embeddings are computed for a
document the first time it is searched, and again only for chunks whose text
changed (vectors are cached by text, see vectors.py).
"""

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from app.core.bm25 import BM25
from app.core.chunks import DEFAULT_OVERLAP, DEFAULT_SIZE, Chunk, clause_chunks
from app.core.tokenizer import query_terms
from app.rag.text import KEYWORD_WEIGHT, keywords, searchable_text

SEARCH_LIMIT = 10  # passages handed to the answer step

# texts -> one unit-length vector per text (rows)
Embed = Callable[[Sequence[str]], np.ndarray]


@dataclass(frozen=True)
class Passage:
    start: int  # character span in the document version that was searched
    end: int
    heading: str  # the clause heading, "" if the document has no numbered clauses
    text: str  # the document's exact text at start:end
    score: float  # 0..1, higher is a better match


@dataclass
class _Entry:
    version: int
    title: str
    text: str
    chunks: list[Chunk]
    searchable: list[str]
    word_ids: list[int]  # BM25 passage id of each chunk
    vectors: np.ndarray | None = None  # computed on first search


class PassageIndex:
    def __init__(
        self,
        embed_passages: Embed,
        embed_queries: Embed,
        keyword_weight: float = KEYWORD_WEIGHT,
        size: int = DEFAULT_SIZE,
        overlap: int = DEFAULT_OVERLAP,
    ) -> None:
        if not 0 <= keyword_weight <= 1:
            raise ValueError("keyword_weight must be between 0 and 1")
        self.embed_passages = embed_passages
        self.embed_queries = embed_queries
        self.keyword_weight = keyword_weight
        self.size = size
        self.overlap = overlap
        self._entries: dict[str, _Entry] = {}
        self._words = BM25()
        self._lock = threading.Lock()

    def sync(self, documents: Mapping[str, tuple[str, str, int]]) -> None:
        """Match the index to `documents`: id -> (title, text, version).

        Documents that are new, or whose version or title changed, are
        re-chunked; documents no longer present are dropped.
        """
        with self._lock:
            for doc_id in [d for d in self._entries if d not in documents]:
                self._drop(doc_id)
            for doc_id, (title, text, version) in documents.items():
                entry = self._entries.get(doc_id)
                if entry and entry.version == version and entry.title == title:
                    continue
                self._drop(doc_id)
                chunks = clause_chunks(text, self.size, self.overlap)
                searchable = [searchable_text(title, text, c) for c in chunks]
                word_ids = [self._words.add(query_terms(t)) for t in searchable]
                self._entries[doc_id] = _Entry(
                    version, title, text, chunks, searchable, word_ids
                )

    def version(self, doc_id: str) -> int | None:
        """The version of a document the index holds, or None if it isn't indexed."""
        with self._lock:
            entry = self._entries.get(doc_id)
            return entry.version if entry else None

    def search(
        self, doc_id: str, question: str, limit: int = SEARCH_LIMIT
    ) -> list[Passage]:
        """The `limit` best passages of one document for `question`, best first."""
        with self._lock:
            entry = self._entries.get(doc_id)
            if entry is None:
                raise KeyError(f"document {doc_id!r} is not indexed; call sync() first")
            if not entry.chunks:
                return []
            if entry.vectors is None:
                entry.vectors = self.embed_passages(entry.searchable)
            query_vector = self.embed_queries([question])[0]
            meaning = [float(s) for s in entry.vectors @ query_vector]
            words = keywords(question)
            matches = [self._words.score(words, i) for i in entry.word_ids]

            total = [0.0] * len(entry.chunks)
            for weight, scores in (
                (1 - self.keyword_weight, meaning),
                (self.keyword_weight, matches),
            ):
                low, high = min(scores), max(scores)
                for i, value in enumerate(scores):
                    scaled = (value - low) / (high - low) if high > low else 0.0
                    total[i] += weight * scaled

            order = sorted(
                range(len(entry.chunks)),
                key=lambda i: (-total[i], entry.chunks[i].start, entry.chunks[i].end),
            )
            return [
                Passage(
                    start=(c := entry.chunks[i]).start,
                    end=c.end,
                    heading=c.heading,
                    text=entry.text[c.start : c.end],
                    score=total[i],
                )
                for i in order[:limit]
            ]

    def _drop(self, doc_id: str) -> None:
        entry = self._entries.pop(doc_id, None)
        if entry is not None:
            for word_id in entry.word_ids:
                self._words.remove(word_id)
