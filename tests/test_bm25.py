from app.core.bm25 import BM25


def test_rare_words_count_more_than_common_ones():
    bm25 = BM25(
        [
            ["agreement", "audit"],
            ["agreement", "agreement", "terms"],
            ["agreement", "terms"],
        ]
    )
    assert bm25.idf("audit") > bm25.idf("agreement") > 0
    assert bm25.rank(["agreement", "audit"], range(3))[0] == 0


def test_rank_drops_passages_with_no_query_word_and_breaks_ties_by_id():
    bm25 = BM25([["x"], ["audit"], ["audit"], ["y"]])
    assert bm25.rank(["audit"], [3, 2, 1, 0]) == [1, 2]


def test_repeats_have_diminishing_returns():
    bm25 = BM25([["a", "b"] * 5, ["a"] + ["b"] * 9, ["c"] * 10])
    once, five_times = bm25.score(["a"], 1), bm25.score(["a"], 0)
    assert five_times > once
    assert five_times < 5 * once


def test_longer_passages_are_penalized():
    bm25 = BM25([["audit", "x"], ["audit"] + ["x"] * 20, ["y"]])
    assert bm25.score(["audit"], 0) > bm25.score(["audit"], 1)


def test_repeated_query_words_count_once():
    bm25 = BM25([["audit"], ["x"]])
    assert bm25.score(["audit", "audit"], 0) == bm25.score(["audit"], 0)


def test_empty_corpus():
    bm25 = BM25([])
    assert len(bm25) == 0
    assert bm25.rank(["audit"], []) == []


def test_add_and_remove_match_building_from_scratch():
    a, b, c = ["audit", "books"], ["notice", "mail"], ["audit", "notice"]
    grown = BM25([a, b])
    added = grown.add(c)
    grown.remove(0)

    fresh = BM25([b, c])
    assert len(grown) == len(fresh) == 2
    assert added == 2  # ids are never reused or renumbered
    for word in ("audit", "notice", "mail", "books"):
        assert grown.idf(word) == fresh.idf(word)
    assert grown.score(["audit", "notice"], 2) == fresh.score(["audit", "notice"], 1)


def test_removed_passages_cannot_be_scored_and_remove_is_idempotent():
    import pytest

    bm25 = BM25([["audit"], ["x"]])
    bm25.remove(0)
    bm25.remove(0)
    assert len(bm25) == 1
    with pytest.raises(KeyError):
        bm25.score(["audit"], 0)
    assert bm25.idf("audit") == bm25.idf("never-seen")  # no stale counts left
