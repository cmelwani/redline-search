import time

from app.core.tokenizer import Token, query_terms, tokenize


def terms(text: str) -> list[str]:
    return [t.term for t in tokenize(text)]


def test_splits_on_spaces_and_punctuation():
    assert terms("The Customer's fee (30-days).") == [
        "the",
        "customer",
        "s",
        "fee",
        "30",
        "days",
    ]


def test_spans_point_into_the_original_text():
    text = "The  Customer\nshall PAY."
    for token in tokenize(text):
        assert text[token.start : token.end].casefold() == token.term
    assert list(tokenize(text))[1] == Token("customer", 5, 13)


def test_matching_form_is_case_folded():
    assert terms("CUSTOMER Customer customer") == ["customer"] * 3
    assert terms("Straße") == terms("STRASSE")  # casefold handles more than lower()


def test_letters_from_any_language_are_words():
    assert terms("Société Générale") == ["société", "générale"]


def test_underscores_and_symbols_separate_words():
    assert terms("foo_bar $120,000 a/b") == ["foo", "bar", "120", "000", "a", "b"]


def test_no_words():
    assert terms("") == []
    assert terms("  !!! ... ---") == []


def test_query_uses_the_same_rule():
    assert query_terms("Confidential   INFORMATION!") == ["confidential", "information"]
    assert query_terms("30-days") == query_terms("30 days")


def test_tokenizing_a_large_document_is_fast():
    text = "The Customer shall pay all invoices within 30 days. " * 200_000  # ~10 MB
    start = time.perf_counter()
    count = sum(1 for _ in tokenize(text))
    elapsed = time.perf_counter() - start
    assert count == 9 * 200_000
    assert elapsed < 5  # record the real number for the README
