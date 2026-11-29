"""Retrieval test: does search put the clause a lawyer marked in front of the model?

Ground truth is CUAD's lawyer labels: for each contract and clause type
("Governing Law", "Insurance", ...) they mark the exact character spans of the
clause, or nothing if the contract has no such clause.

A retriever gets one question about one contract and returns ranked character
spans of that contract: the text it would hand to the model. A question counts
as found at k when the first k spans contain at least half of some passage the
lawyers marked. Questions about clauses a contract doesn't have are not scored
here: a retriever always returns something, so there is nothing to find.

Pure logic, like app/core: no printing, no command line. scripts/eval_retrieval.py
runs it.
"""

import json
import zipfile
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.bm25 import BM25
from app.core.chunks import (
    DEFAULT_OVERLAP,
    DEFAULT_SIZE,
    Chunk,
    chunk_spans,
    clause_chunks,
)
from app.core.index import InvertedIndex
from app.core.search import MAX_LIMIT, SearchableDoc, search
from app.core.tokenizer import query_terms

Span = tuple[int, int]  # (start, end) character positions, end exclusive

LABELS_PATH = "CUAD_v1/CUAD_v1.json"  # inside CUAD_v1.zip
MIN_COVERAGE = 0.5  # share of a marked passage the retrieved text must contain

# Questions about one contract, keyed by the CUAD clause type that answers them.
# Three phrasings each, because results can swing a lot with wording alone:
#   1. a full question from someone outside the legal team (the original set);
#   2. the same need, put another way, in everyday words;
#   3. a short search-box query.
# Written before any results for phrasings 2 and 3 were seen. Don't tune
# them to the scores: they stand in for how real people ask.
QUESTIONS: dict[str, tuple[str, ...]] = {
    "Anti-Assignment": (
        "Can we assign this contract to a new entity without asking permission?",
        "Does either side need consent to transfer this agreement to someone else?",
        "assignment restrictions",
    ),
    "Audit Rights": (
        "Can the other party audit our books under this agreement?",
        "Is anyone allowed to inspect the other side's records?",
        "audit rights",
    ),
    "Cap On Liability": (
        "What's our liability cap in this agreement?",
        "Is there a maximum amount either side can be on the hook for?",
        "limit on damages",
    ),
    "Expiration Date": (
        "When does this agreement expire?",
        "How long does this contract last?",
        "contract end date",
    ),
    "Governing Law": (
        "What law governs this contract?",
        "Which state's or country's laws apply to this agreement?",
        "governing law",
    ),
    "Insurance": (
        "What insurance does the other party have to carry?",
        "Do they need to have insurance coverage, and how much?",
        "insurance obligations",
    ),
    "Ip Ownership Assignment": (
        "Who owns the IP created under this agreement?",
        "If something new gets invented while working together, who gets to keep it?",
        "ownership of work product",
    ),
    "Irrevocable Or Perpetual License": (
        "Is the license perpetual, or does it end with the contract?",
        "Can the license ever be taken away, or is it forever?",
        "license duration",
    ),
    "Liquidated Damages": (
        "Are there liquidated damages if a party misses a deadline?",
        "Is there a fixed penalty amount if someone doesn't deliver?",
        "liquidated damages",
    ),
    "Minimum Commitment": (
        "Is there a minimum amount we have to buy or sell?",
        "Do we have to hit a certain order volume each year?",
        "minimum order quantity",
    ),
    "No-Solicit Of Employees": (
        "Are we restricted from hiring the other company's employees?",
        "Can we poach their staff?",
        "non-solicitation of employees",
    ),
    "Non-Compete": (
        "Can we work with a competitor without breaching this agreement?",
        "Are we allowed to sell competing products?",
        "restrictions on competition",
    ),
    "Non-Disparagement": (
        "Can we say anything negative about the other party publicly?",
        "Are we allowed to criticize them in public?",
        "non-disparagement",
    ),
    "Post-Termination Services": (
        "After termination, does anyone have to keep providing services or support?",
        "What happens with ongoing support once the contract ends?",
        "obligations after termination",
    ),
    "Termination For Convenience": (
        "Can we terminate this deal early without cause?",
        "Can we walk away from this contract if it isn't working for us?",
        "early termination rights",
    ),
    "Warranty Duration": (
        "How long is the warranty under this agreement?",
        "How long are the products guaranteed for?",
        "warranty period",
    ),
}


@dataclass(frozen=True)
class Case:
    doc_id: str  # file name in the corpus folder
    category: str  # CUAD clause type
    question: str
    gold: tuple[Span, ...]  # passages the lawyers marked; empty if the clause is absent
    phrasing: int = 0  # which of the clause type's phrasings (0 = the first)


Retriever = Callable[[Case], Sequence[Span]]  # ranked spans of case.doc_id, best first


# ---------- Ground truth ----------


def load_cases(
    archive: Path,
    corpus_dir: Path,
    questions: Mapping[str, str | Sequence[str]] = QUESTIONS,
) -> tuple[dict[str, str], list[Case]]:
    """CUAD labels for the contracts in corpus_dir.

    One Case per contract, clause type and phrasing of its question.

    Returns the contract texts (doc_id -> text) and the cases. Raises ValueError
    if a contract file differs from CUAD's copy, since every label is a character
    position and would point at the wrong text.
    """
    with zipfile.ZipFile(archive) as zf:
        entries = json.loads(zf.read(LABELS_PATH))["data"]

    texts: dict[str, str] = {}
    cases: list[Case] = []
    for entry in entries:
        path = corpus_dir / f"{entry['title']}.txt"
        if not path.exists():
            continue  # not one of the contracts in this corpus
        text = path.read_text(encoding="utf-8")
        labelled = entry["paragraphs"][0]
        if labelled["context"] != text:
            raise ValueError(f"{path.name}: text differs from CUAD's copy")
        texts[path.name] = text

        for qa in labelled["qas"]:
            category = qa["id"].split("__")[-1]
            if category not in questions:
                continue
            gold = set()
            for answer in qa["answers"]:
                start = answer["answer_start"]
                end = start + len(answer["text"])
                if text[start:end] != answer["text"]:
                    raise ValueError(f"{path.name}: {category} label is off at {start}")
                gold.add((start, end))
            asked = questions[category]
            phrasings = (asked,) if isinstance(asked, str) else tuple(asked)
            for i, question in enumerate(phrasings):
                cases.append(
                    Case(path.name, category, question, tuple(sorted(gold)), i)
                )
    return texts, cases


# ---------- Scoring ----------


def merge(spans: Sequence[Span]) -> list[Span]:
    """Sorted spans with overlapping or touching ones joined."""
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def coverage(gold: Span, retrieved: Sequence[Span]) -> float:
    """Share of the gold span's characters that fall inside the retrieved spans."""
    start, end = gold
    if end <= start:
        return 0.0
    inside = sum(
        max(0, min(end, r_end) - max(start, r_start))
        for r_start, r_end in merge(retrieved)
    )
    return inside / (end - start)


def is_found(gold: Sequence[Span], retrieved: Sequence[Span]) -> bool:
    """True if the retrieved text contains at least half of some marked passage."""
    return any(coverage(g, retrieved) >= MIN_COVERAGE for g in gold)


def characters(spans: Sequence[Span]) -> int:
    """How much text the spans hand to the model, counting overlaps once."""
    return sum(end - start for start, end in merge(spans))


@dataclass(frozen=True)
class CategoryScore:
    category: str
    scored: int  # contracts that have this clause
    found: int

    @property
    def recall(self) -> float:
        return self.found / self.scored if self.scored else 0.0


@dataclass(frozen=True)
class Score:
    k: int
    categories: list[CategoryScore]  # in category order
    scored: int
    found: int
    skipped: int  # cases where the contract has no such clause
    mean_characters: float  # text handed to the model per scored question

    @property
    def recall(self) -> float:
        return self.found / self.scored if self.scored else 0.0


def score(cases: Sequence[Case], rankings: Sequence[Sequence[Span]], k: int) -> Score:
    """Recall at k: rankings[i] is the retriever's answer for cases[i]."""
    if len(cases) != len(rankings):
        raise ValueError("one ranking per case")
    by_category: dict[str, list[bool]] = {}
    chars = 0
    skipped = 0
    for case, ranking in zip(cases, rankings):
        if not case.gold:
            skipped += 1
            continue
        top = ranking[:k]
        by_category.setdefault(case.category, []).append(is_found(case.gold, top))
        chars += characters(top)

    categories = [
        CategoryScore(name, len(results), sum(results))
        for name, results in sorted(by_category.items())
    ]
    scored = sum(c.scored for c in categories)
    return Score(
        k=k,
        categories=categories,
        scored=scored,
        found=sum(c.found for c in categories),
        skipped=skipped,
        mean_characters=chars / scored if scored else 0.0,
    )


# ---------- Baselines: the search the app has today ----------

# Filler words a person types but no search should look for.
FILLER = frozenset(
    [
        "a",
        "about",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "if",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "s",
        "that",
        "the",
        "there",
        "this",
        "to",
        "under",
        "us",
        "we",
        "what",
        "when",
        "which",
        "who",
        "will",
        "with",
        "without",
    ]
)


class QuestionWordRetriever:
    """Exact-word search with the words of the question, as a non-lawyer would type them.

    Every word of the question except filler ("what", "can", "the", ...) is
    looked up exactly as typed: no synonyms and no other word endings, so
    "terminate" does not find "termination". Each match becomes a window of
    the match plus `radius` characters on each side; windows are ranked by how
    many different question words they contain, then by position. A window
    whose match falls inside one already chosen is skipped, so the results are
    different parts of the contract. Returns at most `limit` windows.
    """

    def __init__(
        self, texts: Mapping[str, str], radius: int = 500, limit: int = 10
    ) -> None:
        self.radius = radius
        self.limit = limit
        self.index = InvertedIndex()
        self.lengths: dict[str, int] = {}
        for doc_id, text in texts.items():
            self.index.index_document(doc_id, text)
            self.lengths[doc_id] = len(text)

    def __call__(self, case: Case) -> list[Span]:
        words = [
            w for w in dict.fromkeys(query_terms(case.question)) if w not in FILLER
        ]
        matches = sorted(
            (*self.index.span(case.doc_id, position), word)
            for word in words
            for position in self.index.postings(word).get(case.doc_id, ())
        )
        starts = [start for start, _, _ in matches]
        length = self.lengths[case.doc_id]

        candidates = []
        for start, end, _ in matches:
            lo, hi = max(0, start - self.radius), min(length, end + self.radius)
            inside = matches[bisect_left(starts, lo) : bisect_right(starts, hi)]
            distinct = len({word for _, w_end, word in inside if w_end <= hi})
            candidates.append((-distinct, start, (lo, hi)))
        candidates.sort()

        chosen: list[Span] = []
        for _, start, span in candidates:
            if len(chosen) == self.limit:
                break
            if not any(lo <= start < hi for lo, hi in chosen):
                chosen.append(span)
        return chosen


# Phrases someone might type into the app's search box for each clause type.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "Anti-Assignment": ("assign", "assignment", "consent"),
    "Audit Rights": ("audit", "inspect", "books and records"),
    "Cap On Liability": ("in no event", "liability", "exceed"),
    "Expiration Date": ("term of this agreement", "expire", "initial term"),
    "Governing Law": ("governed by", "governing law", "laws of"),
    "Insurance": ("insurance", "insured"),
    "Ip Ownership Assignment": ("intellectual property", "ownership", "owned by"),
    "Irrevocable Or Perpetual License": ("perpetual", "irrevocable"),
    "Liquidated Damages": ("liquidated damages", "penalty"),
    "Minimum Commitment": ("minimum", "at least"),
    "No-Solicit Of Employees": ("solicit", "hire", "employ"),
    "Non-Compete": ("compete", "competing", "competitive"),
    "Non-Disparagement": ("disparage", "disparaging", "derogatory"),
    "Post-Termination Services": (
        "upon termination",
        "after termination",
        "following termination",
    ),
    "Termination For Convenience": (
        "for convenience",
        "without cause",
        "terminate this agreement",
    ),
    "Warranty Duration": ("warranty period", "warranty", "warrants"),
}


class KeywordRetriever:
    """The app's phrase search, with keywords a lawyer would pick for each clause type.

    A generous best case: it ignores the question and searches words chosen
    by someone who already knows how contracts phrase each clause.

    For a question it searches the contract for each keyword of the clause
    type, in order, and returns every match as a window of the match plus
    `radius` characters on each side (about one chunk), so it can be compared
    fairly with chunk search. Order: first keyword's matches in document
    order, then the next keyword's.
    """

    def __init__(
        self,
        texts: Mapping[str, str],
        keywords: Mapping[str, Sequence[str]] = KEYWORDS,
        radius: int = 500,
    ) -> None:
        self.keywords = keywords
        self.radius = radius
        self.index = InvertedIndex()
        self.docs: dict[str, SearchableDoc] = {}
        for doc_id, text in texts.items():
            self.index.index_document(doc_id, text)
            self.docs[doc_id] = SearchableDoc(text, 1)

    def __call__(self, case: Case) -> list[Span]:
        doc = self.docs[case.doc_id]
        scope = {case.doc_id: doc}
        spans: list[Span] = []
        seen: set[Span] = set()
        for phrase in self.keywords.get(case.category, ()):
            for hit in search(self.index, scope, phrase, limit=MAX_LIMIT).hits:
                span = (
                    max(0, hit.start - self.radius),
                    min(len(doc.text), hit.end + self.radius),
                )
                if span not in seen:
                    seen.add(span)
                    spans.append(span)
        return spans


# ---------- Chunk search ----------

Chunker = Callable[[str], Sequence[Chunk]]  # contract text -> its chunks


def fixed_chunker(size: int = DEFAULT_SIZE, overlap: int = DEFAULT_OVERLAP) -> Chunker:
    """Fixed-size windows that end at sentence breaks; no headings."""
    return lambda text: [Chunk(s, e, "") for s, e in chunk_spans(text, size, overlap)]


def clause_chunker(size: int = DEFAULT_SIZE, overlap: int = DEFAULT_OVERLAP) -> Chunker:
    """One chunk per numbered clause (long clauses split), each with its heading."""
    return lambda text: clause_chunks(text, size, overlap)


def contract_title(doc_id: str) -> str:
    """A readable contract name from its file name.

    "NETGEAR,INC_04_21_2003-EX-10.16-DISTRIBUTOR AGREEMENT.txt" ->
    "NETGEAR,INC 04 21 2003-EX-10.16-DISTRIBUTOR AGREEMENT"
    """
    return " ".join(doc_id.removesuffix(".txt").replace("_", " ").split())


def searchable_text(doc_id: str, text: str, chunk: Chunk, context: bool) -> str:
    """What a search reads for a chunk: its text with layout whitespace collapsed.

    With `context`, a first line names the contract and the clause heading, so
    a chunk that says only "the Agreement" or "the Company" still says which
    contract and which clause it is part of. Positions always refer to the
    original text; this string is only searched, never shown.
    """
    body = " ".join(text[chunk.start : chunk.end].split())
    if not context:
        return body
    header = contract_title(doc_id)
    if chunk.heading:
        header += f" > {chunk.heading}"
    return f"{header}\n{body}"


def chunk_contracts(
    texts: Mapping[str, str], chunker: Chunker, context: bool
) -> tuple[list[Span], dict[str, list[int]], list[str]]:
    """Every chunk of every contract: spans, chunk ids per contract, searchable text."""
    spans: list[Span] = []
    chunks_of: dict[str, list[int]] = {}
    searchable: list[str] = []
    for doc_id, text in texts.items():
        ids = chunks_of[doc_id] = []
        for chunk in chunker(text):
            ids.append(len(spans))
            spans.append((chunk.start, chunk.end))
            searchable.append(searchable_text(doc_id, text, chunk, context))
    return spans, chunks_of, searchable


class ChunkBM25Retriever:
    """Chunks (fixed-size by default) ranked by BM25 on the question's words.

    Every contract is cut into chunks once; word rarity is measured across
    all chunks of all contracts. For a question, only the chunks of the
    contract being asked about are ranked. Filler words are dropped first,
    as in QuestionWordRetriever, so the two differ only in chunking and ranking.
    With `context`, each chunk's contract name and heading are searched too.
    """

    def __init__(
        self,
        texts: Mapping[str, str],
        size: int = DEFAULT_SIZE,
        overlap: int = DEFAULT_OVERLAP,
        chunker: Chunker | None = None,
        context: bool = False,
    ) -> None:
        chunker = chunker or fixed_chunker(size, overlap)
        self.spans, self.chunks_of, searchable = chunk_contracts(
            texts, chunker, context
        )
        self.searchable = searchable
        self.bm25 = BM25(query_terms(t) for t in searchable)

    def __call__(self, case: Case) -> list[Span]:
        ranked = self.bm25.rank(self._query(case), self.chunks_of[case.doc_id])
        return [self.spans[i] for i in ranked]

    def scores(self, case: Case) -> dict[Span, float]:
        """BM25 score of every chunk of the contract (0 if no question word is in it)."""
        query = self._query(case)
        return {
            self.spans[i]: self.bm25.score(query, i)
            for i in self.chunks_of[case.doc_id]
        }

    def _query(self, case: Case) -> list[str]:
        return [w for w in query_terms(case.question) if w not in FILLER]


# ---------- Hybrid search ----------

RRF_K = 60  # the usual constant; larger values flatten the difference between ranks


class HybridRetriever:
    """Several retrievers merged by reciprocal rank fusion (RRF).

    Each retriever ranks the same contract; a span scores 1 / (RRF_K + rank)
    in every list it appears in (rank 1 = best), and the sums decide the
    order. A span near the top of either list ends up near the top, so word
    search and meaning search can each make up for the other's misses.
    Only ranks are used, never raw scores, so retrievers whose scores aren't
    comparable (BM25 points vs cosine similarity) can be combined.

    The retrievers should cut contracts the same way (e.g. the same chunk
    settings), so the same passage has the same span in every list.
    """

    def __init__(self, retrievers: Sequence[Retriever], k: int = RRF_K) -> None:
        if not retrievers:
            raise ValueError("need at least one retriever")
        self.retrievers = retrievers
        self.k = k

    def __call__(self, case: Case) -> list[Span]:
        scores: dict[Span, float] = {}
        for retrieve in self.retrievers:
            for rank, span in enumerate(retrieve(case), start=1):
                scores[span] = scores.get(span, 0.0) + 1 / (self.k + rank)
        return sorted(scores, key=lambda span: (-scores[span], span))


# ---------- Weighted blend ----------

# Share of the blend given to keyword search: chosen on half of the contracts
# by scripts/eval_retrieval.py (see its "blend weight" table) and checked on
# the other half.
DEFAULT_KEYWORD_WEIGHT = 0.2


class ScoredRetriever(Protocol):
    def scores(self, case: Case) -> Mapping[Span, float]: ...


class BlendRetriever:
    """Several retrievers' scores, each rescaled to 0..1 per question, then weighted.

    score(span) = sum of weight * (score - lowest) / (highest - lowest), using
    the lowest and highest score that retriever gave any chunk of this
    contract. Unlike rank fusion (HybridRetriever), how far ahead a chunk is
    counts, so a small weight really is a small say: keyword search can lift
    a chunk with a rare matching word ("perpetual") without reshuffling the
    rest. A retriever whose scores are all equal (e.g. BM25 when no question
    word appears) has no say. The retrievers must cut contracts the same way.
    """

    def __init__(self, parts: Sequence[tuple[ScoredRetriever, float]]) -> None:
        if not parts or any(weight < 0 for _, weight in parts):
            raise ValueError("need at least one retriever and no negative weights")
        self.parts = parts

    def __call__(self, case: Case) -> list[Span]:
        total: dict[Span, float] = {}
        for retriever, weight in self.parts:
            scores = retriever.scores(case)
            if not scores:
                continue
            low, high = min(scores.values()), max(scores.values())
            for span, value in scores.items():
                scaled = (value - low) / (high - low) if high > low else 0.0
                total[span] = total.get(span, 0.0) + weight * scaled
        return sorted(total, key=lambda span: (-total[span], span))


# ---------- Reranking ----------

RERANK_DEPTH = 20  # how many of the first search's results get re-read

# (question, passage texts) -> one score per passage, higher = better answer
PassageScorer = Callable[[str, Sequence[str]], Sequence[float]]


class RerankRetriever:
    """A first search, then a second model re-orders its top `depth` results.

    `text_of` gives the text the scorer reads for a span of a contract (the
    same searchable text the first search used). Results below `depth` keep
    the first search's order, so recall at k > depth is unchanged.
    """

    def __init__(
        self,
        first: Retriever,
        text_of: Mapping[tuple[str, Span], str],
        scorer: PassageScorer,
        depth: int = RERANK_DEPTH,
    ) -> None:
        self.first = first
        self.text_of = text_of
        self.scorer = scorer
        self.depth = depth

    def __call__(self, case: Case) -> list[Span]:
        ranked = list(self.first(case))
        top = ranked[: self.depth]
        if not top:
            return ranked
        passages = [self.text_of[(case.doc_id, span)] for span in top]
        scores = self.scorer(case.question, passages)
        order = sorted(range(len(top)), key=lambda i: -scores[i])  # stable on ties
        return [top[i] for i in order] + ranked[self.depth :]


def searchable_lookup(retriever: "ChunkBM25Retriever") -> dict[tuple[str, Span], str]:
    """(contract, span) -> the text a chunk search read for that chunk."""
    return {
        (doc_id, retriever.spans[i]): retriever.searchable[i]
        for doc_id, ids in retriever.chunks_of.items()
        for i in ids
    }
