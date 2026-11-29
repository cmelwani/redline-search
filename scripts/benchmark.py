"""Benchmark the change engine and search on large documents.

Measures how cost grows with document size (near-linear?), and what the
inverted index costs and buys (the trade-offs). Calls the core engines
directly, so it measures them, not HTTP.

    python scripts/benchmark.py           # sizes 1, 5, 10, 20 MB
    python scripts/benchmark.py --quick   # sizes 1, 5 MB

Documents are built by repeating the sample contracts, so the vocabulary and
word frequencies look like real contracts. Times are the median of several runs.
"""

import argparse
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # so `app` imports work when run as a script

from app.core.changes import (
    MAX_CHANGES_PER_BATCH,
    Change,
    RangeTarget,
    TextTarget,
    apply_changes,
)
from app.core.index import InvertedIndex
from app.core.search import SearchableDoc, scan_search, search

MB = 1_000_000
MARKER = "Zephyr arbitration clause"  # appears once, at the very end


def contract_text(size_mb: float) -> str:
    """Sample contracts repeated to ~size_mb, ending with one unique phrase."""
    base = "\n\n".join(
        p.read_text() for p in sorted((ROOT / "samples" / "contracts").glob("*.txt"))
    )
    target = int(size_mb * MB)
    return (base * (target // len(base) + 1))[:target] + f"\n\n{MARKER}."


def timed(fn, repeat: int = 5) -> float:
    """Median wall time of fn() in milliseconds."""
    times = []
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        times.append((time.perf_counter() - start) * 1000)
    return statistics.median(times)


def table(title: str, header: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(str(x)) for x in col) for col in zip(header, *rows)]
    print(f"\n{title}")
    print("  " + "  ".join(h.ljust(w) for h, w in zip(header, widths)))
    for row in rows:
        print("  " + "  ".join(str(x).ljust(w) for x, w in zip(row, widths)))


def ms(value: float) -> str:
    return f"{value:,.1f} ms" if value < 1000 else f"{value / 1000:,.2f} s"


# ---------- Change engine ----------


def bench_replace_scaling(sizes: list[float]) -> None:
    rows = []
    for size in sizes:
        text = contract_text(size)
        one = [Change(TextTarget(MARKER), "Mediation clause")]
        every = [Change(TextTarget("Customer", occurrence="all"), "Client")]
        count = text.count("Customer")
        t_one = timed(lambda text=text, one=one: apply_changes(text, one))
        t_all = timed(
            lambda text=text, every=every: apply_changes(text, every), repeat=3
        )
        rows.append(
            [f"{size:g} MB", ms(t_one), ms(t_one / size), f"{count:,}", ms(t_all)]
        )
    table(
        "Replace: one change at the end, and 'Customer' -> 'Client' everywhere",
        ["size", "1 change", "per MB", "matches", "replace all"],
        rows,
    )
    print("  Constant time per MB = linear in document size.")


def bench_naive_vs_one_pass(
    size: float = 10, edits: int = MAX_CHANGES_PER_BATCH
) -> None:
    text = contract_text(size)
    step = len(text) // edits
    positions = [i * step for i in range(edits)]
    changes = [Change(RangeTarget(p, p + 3), "X") for p in positions]

    def naive():
        out = text
        for p in reversed(positions):  # end to start, rebuilding the string each time
            out = out[:p] + "X" + out[p + 3 :]
        return out

    t_engine = timed(lambda: apply_changes(text, changes))
    t_naive = timed(naive, repeat=1)
    assert naive() == apply_changes(text, changes).text  # same result, different cost
    table(
        f"Build step: {edits:,} edits on {size:g} MB",
        ["approach", "time", "cost"],
        [
            ["one pass + join (engine)", ms(t_engine), "O(n + replacements)"],
            ["slice per edit (naive)", ms(t_naive), "O(n x edits)"],
        ],
    )
    print(f"  {t_naive / t_engine:,.0f}x faster with one pass.")


def bench_batch_size(size: float = 5) -> None:
    rows = []
    for c in (1, 10, 100, 500):
        markers = [f"Qmark{i:04d}" for i in range(c)]
        text = (
            contract_text(size) + "\n" + " ".join(markers)
        )  # each target appears once
        changes = [Change(TextTarget(m), "X") for m in markers]
        t = timed(
            lambda text=text, changes=changes: apply_changes(text, changes), repeat=3
        )
        rows.append([str(c), ms(t), ms(t / c)])
    table(
        f"Batch size: text targets in one request ({size:g} MB)",
        ["targets", "time", "per target"],
        rows,
    )
    print(
        "  Each text target is one scan: cost grows with targets x size. Capped at 500."
    )


# ---------- Index and search ----------


def bench_index_build(sizes: list[float]) -> None:
    rows = []
    for size in sizes:
        text = contract_text(size)
        t = timed(
            lambda text=text: InvertedIndex().index_document("doc", text), repeat=3
        )
        rows.append([f"{size:g} MB", ms(t), ms(t / size)])
    table(
        "Index build (also the cost of re-indexing after each change batch)",
        ["size", "time", "per MB"],
        rows,
    )


def bench_index_memory(size: float = 10) -> None:
    text = contract_text(size)
    tracemalloc.start()
    index = InvertedIndex()
    index.index_document("doc", text)
    held, _ = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    words = index.word_count("doc")
    table(
        f"Index memory ({size:g} MB document)",
        ["words", "index size", "vs document"],
        [[f"{words:,}", f"{held / MB:,.0f} MB", f"{held / len(text):.1f}x"]],
    )


def bench_search(size: float = 10) -> None:
    text = contract_text(size)
    index = InvertedIndex()
    index.index_document("doc", text)
    docs = {"doc": SearchableDoc(text, 1)}
    rows = []
    for query in (MARKER, "limitation of liability", "customer"):
        total = search(index, docs, query).total
        t_index = timed(lambda query=query: search(index, docs, query))
        t_scan = timed(lambda query=query: scan_search(docs, query), repeat=1)
        rows.append(
            [
                repr(query),
                f"{total:,}",
                ms(t_index),
                ms(t_scan),
                f"{t_scan / t_index:,.0f}x",
            ]
        )
    table(
        f"Search ({size:g} MB, first page of 20): index vs. reading the whole document",
        ["query", "matches", "index", "scan", "speedup"],
        rows,
    )
    print(
        "  Rare phrases gain most; for very common words, time goes to counting matches."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--quick", action="store_true", help="smaller documents (1 and 5 MB)"
    )
    args = parser.parse_args()
    sizes = [1, 5] if args.quick else [1, 5, 10, 20]
    biggest = sizes[-1] if args.quick else 10

    print(f"Python {sys.version.split()[0]}; documents built from samples/contracts/")
    bench_replace_scaling(sizes)
    bench_naive_vs_one_pass(size=biggest)
    bench_batch_size(size=5)
    bench_index_build(sizes)
    bench_index_memory(size=biggest)
    bench_search(size=biggest)


if __name__ == "__main__":
    main()
