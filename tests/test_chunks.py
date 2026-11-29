from pathlib import Path

import pytest

from app.core.chunks import chunk_spans

CONTRACTS = Path(__file__).parent.parent / "samples" / "contracts"


def texts(text: str, spans) -> list[str]:
    return [text[s:e] for s, e in spans]


def test_short_text_is_one_chunk_without_outer_whitespace():
    assert chunk_spans("  hello world \n") == [(2, 13)]


def test_empty_or_blank_text_has_no_chunks():
    assert chunk_spans("") == []
    assert chunk_spans(" \n\n  ") == []


def test_ends_at_a_sentence_break_and_next_chunk_starts_at_a_word():
    text = "one two three. four five six seven"
    spans = chunk_spans(text, size=25, overlap=3, lookback=15)
    assert texts(text, spans) == ["one two three.", "four five six seven"]


def test_falls_back_to_whitespace_when_no_sentence_break_is_near():
    text = "aaaa bbbb cccc dddd eeee"
    spans = chunk_spans(text, size=12, overlap=0, lookback=6)
    assert texts(text, spans) == ["aaaa bbbb", "cccc dddd", "eeee"]


def test_cuts_a_word_only_when_it_is_longer_than_the_lookback():
    assert chunk_spans("x" * 30, size=10, overlap=0, lookback=5) == [
        (0, 10),
        (10, 20),
        (20, 30),
    ]


def test_sentence_break_after_a_closing_quote():
    text = 'He said "stop." Then more words follow here'
    spans = chunk_spans(text, size=20, overlap=0, lookback=10)
    assert texts(text, spans)[0] == 'He said "stop."'


@pytest.mark.parametrize(
    "size, overlap, lookback", [(10, 10, 5), (10, -1, 5), (10, 2, 0), (10, 2, 11)]
)
def test_rejects_bad_settings(size, overlap, lookback):
    with pytest.raises(ValueError):
        chunk_spans("text", size, overlap, lookback)


@pytest.mark.parametrize("path", sorted(CONTRACTS.glob("*.txt")), ids=lambda p: p.name)
def test_chunks_of_real_contracts_follow_the_rules(path):
    text = path.read_text(encoding="utf-8")
    spans = chunk_spans(text, size=1000, overlap=150, lookback=200)
    assert spans

    covered = [False] * len(text)
    previous = None
    for start, end in spans:
        chunk = text[start:end]
        assert 0 < end - start <= 1000
        assert chunk == chunk.strip()  # no outer whitespace
        # Starts at a word and ends at a word end (these contracts have no
        # word longer than the lookback, so no word is ever split).
        assert start == 0 or text[start - 1].isspace()
        assert end == len(text) or text[end].isspace()
        if previous:
            assert previous[0] < start < previous[1] + 1000  # forward, no jumps
        previous = (start, end)
        for i in range(start, end):
            covered[i] = True

    # Every non-whitespace character is in some chunk.
    assert all(covered[i] or c.isspace() for i, c in enumerate(text))


def test_default_lookback_scales_with_size():
    # size 50 -> lookback 10: "aaaa..." has no break in the last 10 characters
    # of the first window except the space at 44.
    text = "a" * 44 + " " + "b" * 30
    assert chunk_spans(text, size=50, overlap=0) == [(0, 44), (45, 75)]


# ---------- clause_chunks ----------

from app.core.chunks import clause_chunks

CONTRACT = (
    "This Distribution Agreement is made between Acme and Beta. " * 3
    + "\n\n1. APPOINTMENT\n\n"
    + "Acme appoints Beta as distributor. " * 5
    + "\n\n2. TERRITORY\n\n"
    + "Beta may sell in Canada only. " * 5
    + "\n\n2.1 Exceptions. "
    + "Except Mexico. " * 10
    + "\n\n3. TERM\n\nTen years.\n\n4. NOTICES\n\n"
    + "Notices go by mail. " * 8
)


def test_clause_chunks_follow_numbered_clauses_with_their_headings():
    chunks = clause_chunks(CONTRACT)
    assert [c.heading for c in chunks] == [
        "Opening",
        "1. APPOINTMENT",
        "2. TERRITORY",
        "2. TERRITORY > 2.1 Exceptions.",  # a subclause names its clause
        "3. TERM / 4. NOTICES",  # a clause too short to stand alone joins the next
    ]
    assert CONTRACT[chunks[1].start :].startswith("1. APPOINTMENT")
    assert CONTRACT[chunks[4].start :].startswith("3. TERM")
    assert chunks[-1].end == len(CONTRACT.rstrip())


def test_long_clauses_are_split_and_every_piece_keeps_the_heading():
    chunks = clause_chunks(CONTRACT, size=100, overlap=0)
    appointment = [c for c in chunks if c.heading == "1. APPOINTMENT"]
    assert len(appointment) > 1
    assert all(c.end - c.start <= 100 for c in chunks)


def test_unnumbered_documents_fall_back_to_fixed_chunks():
    text = (
        "Prices:\n10 Units at $5 each.\nSee 4. Notices for details.\n"  # not headings
        "1. One heading\n2. Two headings\nThat is all."
    )
    chunks = clause_chunks(text)
    assert [c.heading for c in chunks] == [""]
    assert [(c.start, c.end) for c in chunks] == chunk_spans(text)


def test_article_and_section_headings():
    text = (
        "ARTICLE I\nDEFINITIONS\n"
        + "Words mean things. " * 10
        + "\nARTICLE II\nTERM\n"
        + "It lasts a year. " * 10
        + "\nSection 3 Notices. "
        + "Write to us. " * 12
    )
    assert [c.heading for c in clause_chunks(text)] == [
        "ARTICLE I",
        "ARTICLE II",
        "Section 3 Notices.",
    ]
