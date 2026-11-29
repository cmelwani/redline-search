"""Test the full question -> answer pipeline against CUAD's lawyer labels.

For a sample of questions it runs exactly what POST /documents/{id}/ask runs
(app/rag): search the contract, then ask Claude, then check every quote. Two
kinds of question are sampled, half each:

  - the contract HAS the clause (lawyers marked it): Claude should say it is
    answered and cite text that overlaps the marked clause;
  - the contract has NO such clause (lawyers marked nothing): Claude should not
    claim it is answered ("related" or "not covered" are both right). An
    "answered" here can still be fair (lawyers' labels are narrow), so read
    those by hand before calling them wrong.

This calls the Claude API and costs money: --dry-run first shows the sample
and an estimate without calling anything.

    python scripts/eval_answers.py --dry-run             # free: sample + estimate
    python scripts/eval_answers.py --sample 20           # about $0.50
    python scripts/eval_answers.py --sample 20 --show 5  # plus 5 answers in full
    python scripts/eval_answers.py --model claude-haiku-5-5  # another model

Needs ANTHROPIC_API_KEY, requirements-rag.txt, and the retrieval test's
cached vectors (run scripts/eval_retrieval.py once first).
"""

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from eval_retrieval import ARCHIVE, CACHE, CORPUS, app_engine

from app.eval.retrieval import (
    Case,
    clause_chunker,
    contract_title,
    load_cases,
)

ASSUMED_OUTPUT_TOKENS = 600  # for --dry-run: answer + low-effort thinking


def sample(cases: list[Case], size: int, seed: int) -> list[Case]:
    """`size` questions, half about clauses the contract has, half about ones it lacks.

    Spread over clause types and phrasings; the same seed gives the same sample.
    """
    rng = random.Random(seed)
    present = [c for c in cases if c.gold]
    absent = [c for c in cases if not c.gold]
    rng.shuffle(present)
    rng.shuffle(absent)

    def spread(pool: list[Case], n: int) -> list[Case]:
        by_type: dict[str, list[Case]] = {}
        for case in pool:
            by_type.setdefault(case.category, []).append(case)
        picked, types = [], sorted(by_type)
        while len(picked) < n and any(by_type.values()):
            for t in types:
                if by_type[t] and len(picked) < n:
                    picked.append(by_type[t].pop())
        return picked

    half = size // 2
    return spread(present, size - half) + spread(absent, half)


def overlaps(span: tuple[int, int], gold: tuple[tuple[int, int], ...]) -> bool:
    start, end = span
    return any(start < g_end and g_start < end for g_start, g_end in gold)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sample", type=int, default=20, help="questions to ask")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true", help="no API calls")
    parser.add_argument("--show", type=int, default=0, help="answers to print in full")
    parser.add_argument(
        "--model", default=None, help="Claude model to answer with (default: the app's)"
    )
    args = parser.parse_args()

    from app.eval.embeddings import MODEL, ChunkEmbeddingRetriever, LocalEmbedder
    from app.rag.answer import MODEL as DEFAULT_MODEL
    from app.rag.answer import PRICES, AnswerError, answer_question, prompt

    model = args.model or DEFAULT_MODEL
    if model not in PRICES:
        parser.error(
            f"no price known for {model}; add it to PRICES in app/rag/answer.py"
        )
    price = PRICES[model]
    texts, cases = load_cases(ARCHIVE, CORPUS)
    picked = sample(cases, args.sample, args.seed)
    embedder = LocalEmbedder(MODEL, CACHE, "", "")
    legal = ChunkEmbeddingRetriever(
        texts,
        embedder.passages,
        embedder.queries,
        chunker=clause_chunker(),
        context=True,
    )
    engine = app_engine(texts, legal)
    from app.rag.passages import SEARCH_LIMIT

    prompts = []
    for case in picked:
        passages = engine.index.search(case.doc_id, case.question, SEARCH_LIMIT)
        prompts.append((case, passages))

    with_clause = sum(bool(c.gold) for c in picked)
    print(
        f"{len(picked)} questions: {with_clause} about a clause the contract has,"
        f" {len(picked) - with_clause} about one it lacks"
    )
    if args.dry_run:
        chars = sum(
            len(prompt(contract_title(c.doc_id), c.question, ps)) for c, ps in prompts
        )
        input_tokens = chars / 4 + 600 * len(prompts)  # + system prompt
        output_tokens = ASSUMED_OUTPUT_TOKENS * len(prompts)
        cost = (input_tokens * price[0] + output_tokens * price[1]) / 1e6
        print(
            f"estimated: {input_tokens:,.0f} input + {output_tokens:,.0f} output"
            f" tokens on {model}, about ${cost:.2f}"
            f" (${cost / len(prompts):.3f} per question)"
        )
        for case, _ in prompts[:5]:
            print(f"  - {case.category}: {case.question!r} ({case.doc_id[:50]})")
        return

    import anthropic

    client = anthropic.Anthropic()
    results = []
    totals = {"input": 0, "output": 0}
    for n, (case, passages) in enumerate(prompts, start=1):
        try:
            answer = answer_question(
                client, contract_title(case.doc_id), case.question, passages, model
            )
        except (AnswerError, anthropic.APIError) as e:  # report it and carry on
            print(f"  {n:>3}. {case.category}: FAILED ({type(e).__name__}: {e})")
            results.append({"case": case, "error": str(e)})
            continue
        totals["input"] += answer.input_tokens
        totals["output"] += answer.output_tokens
        retrieved = any(overlaps((p.start, p.end), case.gold) for p in passages)
        cited = any(overlaps((c.start, c.end), case.gold) for c in answer.citations)
        if case.gold:
            ok = answer.found and cited
            verdict = (
                "ok"
                if ok
                else (
                    "answered, wrong cite"
                    if answer.found
                    else f"MISSED ({answer.coverage})"
                )
            )
        else:
            ok = not answer.found
            verdict = (
                f"ok ({answer.coverage})" if ok else "said answered (check by hand)"
            )
        print(f"  {n:>3}. {case.category}: {verdict}")
        results.append(
            {
                "case": case,
                "answer": answer,
                "ok": ok,
                "retrieved": retrieved,
                "cited_gold": cited,
            }
        )

    answered = [r for r in results if "answer" in r]
    has = [r for r in answered if r["case"].gold]
    lacks = [r for r in answered if not r["case"].gold]
    cost = (totals["input"] * price[0] + totals["output"] * price[1]) / 1e6

    def share(rows, key) -> str:
        return f"{sum(r[key] for r in rows)}/{len(rows)}" if rows else "-"

    print("\nresults")
    print(f"  clause present: answered and cited it  {share(has, 'ok')}")
    print(f"    (cited the marked clause, any label: {share(has, 'cited_gold')})")
    print(f"    (search had found it: {share(has, 'retrieved')})")
    print(f"  clause absent: didn't claim an answer  {share(lacks, 'ok')}")
    for state in ("answered", "related", "not_covered"):
        count = sum(r["answer"].coverage == state for r in answered)
        print(f"    {state:12} {count}")
    dropped = sum(len(r["answer"].dropped_quotes) for r in answered)
    kept = sum(len(r["answer"].citations) for r in answered)
    print(f"  quotes: {kept} checked and kept, {dropped} dropped (not in the text)")
    print(f"  failures: {len(results) - len(answered)}")
    print(
        f"  cost: {totals['input']:,} input + {totals['output']:,} output tokens,"
        f" about ${cost:.2f}"
    )

    for r in [r for r in answered if not r["ok"]][: args.show] or answered[: args.show]:
        case, answer = r["case"], r["answer"]
        print(f"\n--- {case.category} | {case.doc_id[:60]}\nQ: {case.question}")
        print(f"A ({answer.coverage}): {answer.text}")
        for c in answer.citations:
            print(f"   [{c.passage}] {c.heading}: {' '.join(c.quote.split())[:160]}")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = CACHE / f"answer-eval-{model}-{stamp}.json"
    out.write_text(
        json.dumps(
            [
                {
                    "contract": r["case"].doc_id,
                    "clause_type": r["case"].category,
                    "question": r["case"].question,
                    "has_clause": bool(r["case"].gold),
                    "ok": r.get("ok"),
                    "error": r.get("error"),
                    "coverage": r["answer"].coverage if "answer" in r else None,
                    "found": r["answer"].found if "answer" in r else None,
                    "answer": r["answer"].text if "answer" in r else None,
                    "quotes": [c.quote for c in r["answer"].citations]
                    if "answer" in r
                    else [],
                }
                for r in results
            ],
            indent=2,
        )
    )
    print(f"\nsaved every answer to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
