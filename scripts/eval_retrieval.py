"""Score a retriever against CUAD's lawyer labels (see app/eval/retrieval.py).

For each of the 80 CUAD contracts and each clause type in QUESTIONS, ask about
that contract (three phrasings each) and check whether the top k results
contain the clause the lawyers marked. Prints recall at several k, by clause
type and by phrasing.

    python scripts/eval_retrieval.py               # the main comparison
    python scripts/eval_retrieval.py --all         # plus every earlier experiment
    python scripts/eval_retrieval.py --details     # plus a full table per retriever
    python scripts/eval_retrieval.py --misses 5    # plus 5 missed clauses each
    python scripts/eval_retrieval.py --no-models   # only the word-based searches

Needs data/cache/CUAD_v1.zip and data/corpus/cuad/ (scripts/fetch_corpus.py).
No paid model calls, so it is free to run as often as you like. The embedding
and rerank searches need requirements-rag.txt. Their first run downloads the
models (about 600 MB, 130 MB and 90 MB) and embeds and reranks every chunk,
which takes a while (about half an hour for the legal model); later runs use
the caches in data/cache/ and take seconds.
"""

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # so `app` imports work when run as a script

from app.eval.retrieval import (
    RERANK_DEPTH,
    BlendRetriever,
    Case,
    ChunkBM25Retriever,
    HybridRetriever,
    KeywordRetriever,
    QuestionWordRetriever,
    RerankRetriever,
    Retriever,
    Score,
    Span,
    chunk_contracts,
    clause_chunker,
    contract_title,
    fixed_chunker,
    is_found,
    load_cases,
    score,
    searchable_lookup,
)

ARCHIVE = ROOT / "data" / "cache" / "CUAD_v1.zip"
CORPUS = ROOT / "data" / "corpus" / "cuad"
CACHE = ROOT / "data" / "cache"  # embedding vectors, so later runs are instant
KS = (1, 3, 5, 10)


@dataclass
class Setup:
    retrievers: dict[str, tuple[str, Retriever]]  # code -> (description, retriever)
    after: list[Callable[[], None]] = field(default_factory=list)  # e.g. save caches


BLEND_WEIGHTS = (0.1, 0.2, 0.3, 0.5)  # keyword shares tried in the blend


def retrievers(
    texts: dict[str, str], models: bool, rerank: bool, everything: bool
) -> Setup:
    """The retrievers to compare, by short code. Add new ones here.

    By default: the references (Q, L), keyword and legal-embedding search
    alone, blends of the two at each weight in BLEND_WEIGHTS, and the previous
    best pipeline. `everything` adds every earlier experiment.
    """
    found: dict[str, tuple[str, Retriever]] = {
        "Q": (
            "question words, exact-word search (test-only)",
            QuestionWordRetriever(texts, limit=max(KS)),
        ),
        "L": ("lawyer keywords, the app's search (best case)", KeywordRetriever(texts)),
    }
    setup = Setup(found)
    variants = {  # code prefix -> (description, chunker, context line)
        "F": ("fixed 1,000-char chunks", fixed_chunker(), False),
        "C": ("clause chunks", clause_chunker(), False),
        "X": ("clause chunks + contract/heading", clause_chunker(), True),
    }
    words = {
        code: ChunkBM25Retriever(texts, chunker=chunker, context=context)
        for code, (_, chunker, context) in variants.items()
        if everything or code == "X"
    }
    for code, retriever in words.items():
        found[f"{code}-B"] = (f"{variants[code][0]}, BM25", retriever)
    if not models:
        return setup

    # Imported here: needs requirements-rag.txt, which the app doesn't.
    from app.eval.embeddings import (
        MODEL,
        OTHER_MODELS,
        RERANK_MODEL,
        ChunkEmbeddingRetriever,
        LocalEmbedder,
        LocalReranker,
    )

    label = variants["X"][0]

    def embedded(model: str, query_prefix: str, passage_prefix: str, code: str):
        embedder = LocalEmbedder(model, CACHE, query_prefix, passage_prefix)
        _, chunker, context = variants[code]
        return ChunkEmbeddingRetriever(
            texts, embedder.passages, embedder.queries, chunker=chunker, context=context
        )

    # The default: legal embeddings, alone and blended with a little BM25.
    legal = embedded(MODEL, "", "", "X")
    found["XL-E"] = (f"{label}, legal embeddings ({MODEL})", legal)
    for weight in BLEND_WEIGHTS:
        found[f"XL-W{round(weight * 100)}"] = (
            f"{label}, legal embeddings + {weight:.0%} BM25 (score blend)",
            BlendRetriever([(legal, 1 - weight), (words["X"], weight)]),
        )
    found["APP"] = (
        "the app's own search engine (app/rag/passages.py), should equal XL-W20",
        app_engine(texts, legal),
    )

    # The previous best: small embeddings + BM25 by rank fusion, then reranked.
    small = embedded(*OTHER_MODELS["small"], "X")
    previous = HybridRetriever([words["X"], small])
    reranker = LocalReranker(RERANK_MODEL, cache_dir=CACHE) if rerank else None
    if reranker is not None:
        setup.after.append(reranker.save)
        found["P"] = (
            (
                f"previous best: {label}, small embeddings + BM25 (rank fusion),"
                f" top {RERANK_DEPTH} reranked ({RERANK_MODEL})"
            ),
            RerankRetriever(previous, searchable_lookup(words["X"]), reranker),
        )
    if not everything:
        return setup

    # Every earlier experiment.
    small_model = OTHER_MODELS["small"][0]
    hybrids = {}
    for code in ("F", "C", "X"):
        meaning = small if code == "X" else embedded(*OTHER_MODELS["small"], code)
        found[f"{code}-E"] = (
            f"{variants[code][0]}, embeddings ({small_model})",
            meaning,
        )
        hybrids[code] = HybridRetriever([words[code], meaning])
        found[f"{code}-H"] = (
            f"{variants[code][0]}, hybrid BM25 + embeddings",
            hybrids[code],
        )
    hybrids["XL"] = HybridRetriever([words["X"], legal])
    found["XL-H"] = (f"{label}, hybrid BM25 + legal embeddings", hybrids["XL"])
    if reranker is None:
        return setup
    for code in ("F", "X", "XL"):
        found[f"{code}-H+R"] = (
            f"{found[f'{code}-H'][0]}, top {RERANK_DEPTH} reranked ({RERANK_MODEL})",
            RerankRetriever(
                hybrids[code],
                searchable_lookup(words["X" if code == "XL" else code]),
                reranker,
            ),
        )
    return setup


class AppEngine:
    """The app's PassageIndex, driven the way the app drives it, as a retriever."""

    def __init__(self, index, limit: int) -> None:
        self.index = index
        self.limit = limit

    def __call__(self, case: Case) -> list[Span]:
        passages = self.index.search(case.doc_id, case.question, self.limit)
        return [(p.start, p.end) for p in passages]


def app_engine(texts: dict[str, str], legal) -> AppEngine:
    """The app's engine over the test contracts, reusing the test's vectors.

    Each contract is titled as the test titles it, so the app embeds exactly
    the texts the test embedded; their vectors are looked up rather than
    recomputed (the app's own cache uses a different layout).
    """
    import numpy as np

    from app.rag.passages import PassageIndex

    _, _, searchable = chunk_contracts(texts, clause_chunker(), True)
    known = dict(zip(searchable, legal.vectors))

    def passages(batch):
        return np.stack([known[t] for t in batch])

    index = PassageIndex(passages, legal.embed_queries)
    index.sync({d: (contract_title(d), t, 1) for d, t in texts.items()})
    return AppEngine(index, limit=max(KS))


def halves(cases: list[Case]) -> tuple[set[str], set[str]]:
    """Contracts split in two, alternating in name order: (tuning half, check half)."""
    contracts = sorted({case.doc_id for case in cases})
    return set(contracts[0::2]), set(contracts[1::2])


def blend_check(
    cases: list[Case], rankings: dict[str, list[list[Span]]], k: int
) -> None:
    """Pick the keyword weight on one half of the contracts; report it on the other."""
    tune, check = halves(cases)
    codes = ["XL-E"] + [f"XL-W{round(w * 100)}" for w in BLEND_WEIGHTS]
    codes = [c for c in codes if c in rankings]
    if len(codes) < 2:
        return

    def recall(code: str, contracts: set[str]) -> float:
        picked = [i for i, c in enumerate(cases) if c.doc_id in contracts]
        return score(
            [cases[i] for i in picked], [rankings[code][i] for i in picked], k
        ).recall

    print(
        f"\nblend weight, @{k}: chosen on {len(tune)} contracts, checked on {len(check)} others"
    )
    print("  " + "".ljust(8) + f"{'tuning':>8}{'check':>8}")
    for code in codes:
        print(f"  {code.ljust(8)}{recall(code, tune):>8.0%}{recall(code, check):>8.0%}")
    best = max(codes, key=lambda c: recall(c, tune))
    print(
        f"  best on the tuning half: {best}; on the check half it scores"
        f" {recall(best, check):.0%} vs {recall('XL-E', check):.0%} for legal embeddings alone"
    )


def summary(scores: dict[str, list[Score]], names: dict[str, str]) -> None:
    print("\nside by side: share of questions where the marked clause was found")
    width = max(len(code) for code in scores)
    print("  " + "".ljust(width) + "".join(f"{'@' + str(k):>6}" for k in KS) + "   ")
    for code, by_k in scores.items():
        recalls = "".join(f"{s.recall:>6.0%}" for s in by_k)
        print(f"  {code.ljust(width)}{recalls}   {names[code]}")


def by_clause(scores: dict[str, list[Score]], k: int) -> None:
    """One row per clause type, one column per retriever, recall at k."""
    i = KS.index(k)
    codes = list(scores)
    first = scores[codes[0]][i]
    width = max(len(c.category) for c in first.categories)
    print(f"\nby clause type, @{k} (qs = questions scored: contracts x phrasings)")
    print("  " + "".ljust(width) + "    qs" + "".join(f"{c:>7}" for c in codes))
    for row, category in enumerate(first.categories):
        cells = "".join(f"{scores[c][i].categories[row].recall:>7.0%}" for c in codes)
        print(f"  {category.category.ljust(width)}{category.scored:>6}{cells}")


def phrasing_scores(
    cases: list[Case], rankings: list[list[Span]], k: int
) -> list[float]:
    """Recall at k for each phrasing on its own."""
    recalls = []
    for phrasing in sorted({case.phrasing for case in cases}):
        picked = [i for i, case in enumerate(cases) if case.phrasing == phrasing]
        recalls.append(
            score([cases[i] for i in picked], [rankings[i] for i in picked], k).recall
        )
    return recalls


def wording(by_wording: dict[str, list[float]], k: int) -> None:
    """How much each retriever's score depends on how the question is worded."""
    count = len(next(iter(by_wording.values())))
    print(
        f"\nby wording, @{k}: 1 = full question, 2 = everyday rewording,"
        " 3 = short query"
    )
    print(
        "  " + "".ljust(7) + "".join(f"{i + 1:>6}" for i in range(count)) + "  spread"
    )
    for code, recalls in by_wording.items():
        cells = "".join(f"{r:>6.0%}" for r in recalls)
        print(f"  {code.ljust(7)}{cells}  {max(recalls) - min(recalls):>5.0%}")


def report(name: str, cases: list[Case], rankings: list[list[Span]]) -> list[Score]:
    scores = [score(cases, rankings, k) for k in KS]
    first = scores[0]
    print(
        f"\n{name}: {first.scored} questions where the contract has the clause"
        f" ({first.skipped} without it, not scored)"
    )
    header = ["clause type", "contracts"] + [f"@{k}" for k in KS]
    rows = [
        [c.category, str(c.scored)] + [f"{s.categories[i].recall:.0%}" for s in scores]
        for i, c in enumerate(first.categories)
    ]
    rows.append(["ALL", str(first.scored)] + [f"{s.recall:.0%}" for s in scores])
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
    for row in [header, *rows]:
        if row is rows[-1]:
            print("  " + "  ".join("-" * w for w in widths))
        print(
            "  "
            + "  ".join(
                cell.ljust(w) if i == 0 else cell.rjust(w)
                for i, (cell, w) in enumerate(zip(row, widths))
            )
        )
    chars = "  ".join(f"@{s.k} {s.mean_characters:,.0f}" for s in scores)
    print(f"  characters handed to the model per question: {chars}")
    return scores


def show_misses(
    texts: dict[str, str],
    cases: list[Case],
    rankings: list[list[Span]],
    k: int,
    limit: int,
) -> None:
    misses = [
        case
        for case, ranking in zip(cases, rankings)
        if case.gold and not is_found(case.gold, ranking[:k])
    ]
    print(f"\n  first {min(limit, len(misses))} of {len(misses)} misses at @{k}:")
    for case in misses[:limit]:
        start, end = case.gold[0]
        clause = " ".join(texts[case.doc_id][start:end].split())
        print(f"  - {case.category} | {case.doc_id[:60]}")
        print(f"    marked: {clause[:200]}{'...' if len(clause) > 200 else ''}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--details", action="store_true", help="a full table per retriever"
    )
    parser.add_argument("--misses", type=int, default=0, help="missed clauses to print")
    parser.add_argument("--misses-at", type=int, default=3, help="k for --misses")
    parser.add_argument(
        "--no-models",
        action="store_true",
        help="only the word-based searches (no models, no requirements-rag.txt)",
    )
    parser.add_argument("--no-rerank", action="store_true", help="skip the reranker")
    parser.add_argument(
        "--all",
        action="store_true",
        help="also every earlier experiment (slow first run)",
    )
    args = parser.parse_args()

    texts, cases = load_cases(ARCHIVE, CORPUS)
    phrasings = len({case.phrasing for case in cases})
    print(
        f"{len(texts)} contracts, {len(cases)} questions"
        f" ({phrasings} phrasings of each; every score is the average over them)"
    )
    setup = retrievers(texts, not args.no_models, not args.no_rerank, args.all)
    scores, names, by_wording, rankings = {}, {}, {}, {}
    for code, (name, retrieve) in setup.retrievers.items():
        # Questions about a clause the contract lacks aren't scored: skip the work.
        rankings[code] = [list(retrieve(case)) if case.gold else [] for case in cases]
        scores[code] = [score(cases, rankings[code], k) for k in KS]
        names[code] = name
        by_wording[code] = phrasing_scores(cases, rankings[code], 3)
        if args.details:
            report(f"{code}: {name}", cases, rankings[code])
        if args.misses:
            print(f"\n{code}: {name}")
            show_misses(texts, cases, rankings[code], args.misses_at, args.misses)
    for done in setup.after:
        done()
    by_clause(scores, 3)
    wording(by_wording, 3)
    blend_check(cases, rankings, 3)
    summary(scores, names)


if __name__ == "__main__":
    main()
