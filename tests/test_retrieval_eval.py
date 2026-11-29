import json
import zipfile

import pytest

from app.eval.retrieval import (
    LABELS_PATH,
    Case,
    ChunkBM25Retriever,
    HybridRetriever,
    KeywordRetriever,
    QuestionWordRetriever,
    RerankRetriever,
    characters,
    clause_chunker,
    contract_title,
    coverage,
    is_found,
    load_cases,
    merge,
    score,
    searchable_text,
)

# ---------- Spans ----------


def test_merge_joins_overlapping_and_touching_spans():
    assert merge([(10, 20), (0, 5), (15, 30), (30, 35), (40, 41)]) == [
        (0, 5),
        (10, 35),
        (40, 41),
    ]


def test_coverage_counts_overlapping_retrieved_spans_once():
    # gold 0-100; retrieved spans overlap each other inside it
    assert coverage((0, 100), [(0, 40), (20, 60)]) == pytest.approx(0.6)


def test_coverage_ignores_text_outside_the_gold_span():
    assert coverage((100, 200), [(0, 150), (180, 1000)]) == pytest.approx(0.7)
    assert coverage((100, 200), [(0, 100), (200, 300)]) == 0.0


def test_found_needs_half_of_one_marked_passage():
    gold = [(0, 100), (500, 600)]
    assert is_found(gold, [(550, 900)])  # half of the second passage
    assert not is_found(gold, [(51, 100), (500, 549)])  # under half of each


def test_characters_counts_overlaps_once():
    assert characters([(0, 10), (5, 20), (30, 40)]) == 30


# ---------- Scoring ----------


def case(category: str, gold: tuple = ((0, 10),)) -> Case:
    return Case("doc.txt", category, "question?", gold)


def test_score_is_recall_at_k_and_skips_absent_clauses():
    cases = [case("A"), case("A"), case("B"), case("B", gold=())]
    rankings = [
        [(0, 10)],  # found at 1
        [(50, 60), (0, 10)],  # found at 2
        [(50, 60)],  # never found
        [(0, 10)],  # clause absent: not scored
    ]

    at1 = score(cases, rankings, k=1)
    assert (at1.scored, at1.found, at1.skipped) == (3, 1, 1)
    assert [(c.category, c.scored, c.found) for c in at1.categories] == [
        ("A", 2, 1),
        ("B", 1, 0),
    ]

    at2 = score(cases, rankings, k=2)
    assert at2.found == 2
    assert at2.recall == pytest.approx(2 / 3)
    assert at2.mean_characters == pytest.approx((10 + 20 + 10) / 3)


def test_score_needs_one_ranking_per_case():
    with pytest.raises(ValueError):
        score([case("A")], [], k=1)


# ---------- Loading CUAD labels ----------

TEXT = "This Agreement is governed by the laws of Delaware. No assignment."


def write_archive(path, text_in_labels: str, answer_start: int) -> None:
    labels = {
        "data": [
            {
                "title": "Contract",
                "paragraphs": [
                    {
                        "context": text_in_labels,
                        "qas": [
                            {
                                "id": "Contract__Governing Law",
                                "answers": [
                                    {
                                        "text": "governed by the laws of Delaware",
                                        "answer_start": answer_start,
                                    }
                                ],
                            },
                            {"id": "Contract__Insurance", "answers": []},
                            {"id": "Contract__Parties", "answers": []},  # not asked
                        ],
                    }
                ],
            },
            {"title": "Not In Corpus", "paragraphs": [{"context": "", "qas": []}]},
        ]
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(LABELS_PATH, json.dumps(labels))


@pytest.fixture
def corpus(tmp_path):
    folder = tmp_path / "corpus"
    folder.mkdir()
    (folder / "Contract.txt").write_text(TEXT, encoding="utf-8")
    return folder


QUESTIONS = {"Governing Law": "What law?", "Insurance": "What insurance?"}


def test_load_cases_reads_labels_for_contracts_in_the_corpus(tmp_path, corpus):
    archive = tmp_path / "cuad.zip"
    write_archive(archive, TEXT, TEXT.index("governed"))

    texts, cases = load_cases(archive, corpus, QUESTIONS)

    assert texts == {"Contract.txt": TEXT}
    start = TEXT.index("governed")
    assert cases == [
        Case("Contract.txt", "Governing Law", "What law?", ((start, start + 32),)),
        Case("Contract.txt", "Insurance", "What insurance?", ()),
    ]


def test_load_cases_rejects_a_contract_that_differs_from_cuad(tmp_path, corpus):
    archive = tmp_path / "cuad.zip"
    write_archive(archive, TEXT + " extra", TEXT.index("governed"))
    with pytest.raises(ValueError, match="differs"):
        load_cases(archive, corpus, QUESTIONS)


def test_load_cases_rejects_a_label_at_the_wrong_position(tmp_path, corpus):
    archive = tmp_path / "cuad.zip"
    write_archive(archive, TEXT, 0)
    with pytest.raises(ValueError, match="off"):
        load_cases(archive, corpus, QUESTIONS)


# ---------- Question-word baseline ----------


def ask(text: str, question: str, **options) -> list:
    retrieve = QuestionWordRetriever({"doc.txt": text}, **options)
    return retrieve(Case("doc.txt", "Audit Rights", question, ()))


def test_question_words_rank_windows_by_how_many_question_words_they_hold():
    text = "audit" + " " * 50 + "x audit books x" + " " * 50 + "the the the"
    first = text.index("audit", 1)
    spans = ask(text, "Can we audit the books?", radius=10)
    # The window with both "audit" and "books" comes first; the window around
    # "books" is skipped because that match is inside it; then the lone "audit".
    assert spans == [(first - 10, first + len("audit") + 10), (0, len("audit") + 10)]


def test_question_words_match_exact_words_only():
    assert (
        ask("Either party may give notice of termination.", "Can we terminate?") == []
    )


def test_question_words_ignore_filler():
    assert ask("what can we do with this", "What can we do with this?") == []


def test_question_words_return_at_most_limit_windows():
    text = (" " * 40).join(["audit"] * 5)
    assert len(ask(text, "audit", radius=5, limit=2)) == 2


# ---------- Keyword baseline ----------


def test_keyword_retriever_returns_windows_by_keyword_then_position():
    text = "x" * 50 + " insured party " + "y" * 50 + " insurance policy " + "z" * 50
    retrieve = KeywordRetriever(
        {"doc.txt": text, "other.txt": "insurance"},
        keywords={"Insurance": ("insurance", "insured")},
        radius=5,
    )
    spans = retrieve(case("Insurance"))

    insurance = text.index("insurance")
    insured = text.index("insured")
    assert spans == [
        (insurance - 5, insurance + len("insurance") + 5),
        (insured - 5, insured + len("insured") + 5),
    ]


def test_keyword_retriever_clamps_windows_to_the_document():
    retrieve = KeywordRetriever(
        {"doc.txt": "insurance"}, keywords={"Insurance": ("insurance",)}, radius=500
    )
    assert retrieve(case("Insurance")) == [(0, len("insurance"))]


# ---------- Chunk search ----------


def test_chunk_search_ranks_only_the_asked_contract_by_question_words():
    doc = (
        "The parties agree to the terms of this agreement. "
        "Either party may audit the books once a year. "
        "Notices must be in writing."
    )
    retrieve = ChunkBM25Retriever(
        {"doc.txt": doc, "other.txt": "Audit the books. Audit the books."},
        size=50,
        overlap=0,
    )
    spans = retrieve(Case("doc.txt", "Audit Rights", "Can they audit our books?", ()))

    assert [doc[s:e] for s, e in spans] == [
        "Either party may audit the books once a year."
    ]


def test_chunk_search_returns_nothing_when_no_question_word_appears():
    retrieve = ChunkBM25Retriever({"doc.txt": "Notices must be in writing."})
    assert retrieve(Case("doc.txt", "Audit Rights", "Can they audit?", ())) == []


# ---------- Hybrid search ----------


def fixed(*spans):
    return lambda case: list(spans)


A, B, C, D = (0, 10), (10, 20), (20, 30), (30, 40)


def test_hybrid_rewards_spans_ranked_high_in_either_list():
    words = fixed(A, B, C)
    meaning = fixed(C, D, B)
    # A: 1/2; B: 1/3 + 1/4; C: 1/4 + 1/2; D: 1/3  (k=1)
    assert HybridRetriever([words, meaning], k=1)(case("X")) == [C, B, A, D]


def test_hybrid_breaks_ties_by_position():
    assert HybridRetriever([fixed(B), fixed(A)])(case("X")) == [A, B]


def test_hybrid_keeps_spans_only_one_retriever_found():
    assert HybridRetriever([fixed(), fixed(D)])(case("X")) == [D]


def test_hybrid_needs_a_retriever():
    with pytest.raises(ValueError):
        HybridRetriever([])


# ---------- Context and clause chunks ----------

from app.core.chunks import Chunk


def test_contract_title_from_file_name():
    assert contract_title(
        "NETGEAR,INC_04_21_2003-EX-10.16-DISTRIBUTOR AGREEMENT.txt"
    ) == ("NETGEAR,INC 04 21 2003-EX-10.16-DISTRIBUTOR AGREEMENT")


def test_searchable_text_adds_contract_and_heading_only_with_context():
    text = "12.  Governing   Law.\n\nNew York law applies."
    chunk = Chunk(0, len(text), "12. Governing Law.")
    assert searchable_text("Acme_Supply.txt", text, chunk, context=False) == (
        "12. Governing Law. New York law applies."
    )
    assert searchable_text("Acme_Supply.txt", text, chunk, context=True) == (
        "Acme Supply > 12. Governing Law.\n12. Governing Law. New York law applies."
    )
    no_heading = Chunk(0, len(text), "")
    assert searchable_text("Acme.txt", text, no_heading, True).startswith("Acme\n")


def test_context_lets_a_chunk_be_found_by_its_clause_heading():
    # The second piece of a long clause doesn't repeat the heading itself.
    text = (
        "1. CONFIDENTIALITY\n\n"
        + "Each party shall keep the other's secrets. " * 4
        + "\n\n2. INSURANCE\n\n"
        + "Coverage applies. " * 6
        + "The supplier shall maintain a policy of at least one million dollars."
        + "\n\n3. NOTICES\n\n"
        + "Notices go by mail. " * 8
    )
    question = Case("doc.txt", "Insurance", "What insurance must they carry?", ())
    plain = ChunkBM25Retriever(
        {"doc.txt": text}, chunker=clause_chunker(size=120, overlap=0)
    )
    with_context = ChunkBM25Retriever(
        {"doc.txt": text}, chunker=clause_chunker(size=120, overlap=0), context=True
    )
    assert len(with_context(question)) > len(plain(question))


# ---------- Reranking ----------


def test_rerank_reorders_only_the_top_results_by_the_scorer():
    first = fixed(A, B, C, D)
    text_of = {("doc.txt", span): f"passage {span[0]}" for span in (A, B, C, D)}
    seen = []

    def scorer(question, passages):
        seen.append((question, list(passages)))
        return [
            {"passage 0": 0.1, "passage 10": 0.9, "passage 20": 0.5}[p]
            for p in passages
        ]

    reranked = RerankRetriever(first, text_of, scorer, depth=3)(case("X"))

    assert reranked == [B, C, A, D]  # D is below the depth: keeps its place
    assert seen == [("question?", ["passage 0", "passage 10", "passage 20"])]


def test_rerank_keeps_first_order_on_ties_and_handles_no_results():
    text_of = {("doc.txt", A): "a", ("doc.txt", B): "b"}
    tie = RerankRetriever(fixed(A, B), text_of, lambda q, ps: [1.0] * len(ps))
    assert tie(case("X")) == [A, B]
    empty = RerankRetriever(fixed(), text_of, lambda q, ps: [])
    assert empty(case("X")) == []


def test_load_cases_makes_one_case_per_phrasing(tmp_path, corpus):
    archive = tmp_path / "cuad.zip"
    write_archive(archive, TEXT, TEXT.index("governed"))
    questions = {"Governing Law": ("What law?", "governing law")}

    _, cases = load_cases(archive, corpus, questions)

    assert [(c.question, c.phrasing) for c in cases] == [
        ("What law?", 0),
        ("governing law", 1),
    ]
    assert cases[0].gold == cases[1].gold


def test_every_clause_type_has_three_distinct_phrasings():
    from app.eval.retrieval import QUESTIONS

    for category, phrasings in QUESTIONS.items():
        assert len(phrasings) == 3, category
        assert len(set(phrasings)) == 3, category


# ---------- Weighted blend ----------

from app.eval.retrieval import BlendRetriever


class Scored:
    def __init__(self, scores):
        self._scores = scores

    def scores(self, case):
        return self._scores


def test_blend_rescales_each_retriever_then_weights_them():
    meaning = Scored({A: 0.9, B: 0.8, C: 0.5})  # rescaled: A 1, B 0.75, C 0
    words = Scored({A: 0.0, B: 0.0, C: 12.0})  # rescaled: C 1, others 0
    # Mostly meaning: A 0.8, B 0.6, C 0.2 -> order kept.
    assert BlendRetriever([(meaning, 0.8), (words, 0.2)])(case("X")) == [A, B, C]
    # Half and half: A 0.5, B 0.375, C 0.5 -> C ties A and comes after it by position.
    assert BlendRetriever([(meaning, 0.5), (words, 0.5)])(case("X")) == [A, C, B]


def test_blend_ignores_a_retriever_whose_scores_are_all_equal():
    meaning = Scored({A: 0.2, B: 0.9})
    no_matches = Scored({A: 0.0, B: 0.0})  # BM25 when no question word appears
    assert BlendRetriever([(meaning, 0.1), (no_matches, 0.9)])(case("X")) == [B, A]


def test_blend_needs_parts_and_non_negative_weights():
    with pytest.raises(ValueError):
        BlendRetriever([])
    with pytest.raises(ValueError):
        BlendRetriever([(Scored({}), -0.1)])


def test_chunk_bm25_scores_cover_every_chunk_of_the_contract():
    doc = "Either party may audit the books. Notices must be in writing."
    retrieve = ChunkBM25Retriever({"doc.txt": doc}, size=35, overlap=0)
    scores = retrieve.scores(Case("doc.txt", "Audit Rights", "audit?", ()))
    assert len(scores) == 2
    audit, notices = sorted(scores)
    assert scores[audit] > 0 and scores[notices] == 0
