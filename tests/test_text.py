from app.core.text import find_all, occurrence_at

TEXT = "The Customer shall pay the Customer fee. Customers may audit."


def test_find_all_is_exact_and_case_sensitive():
    assert find_all(TEXT, "Customer") == [
        4,
        27,
        41,
    ]  # includes the one inside "Customers"
    assert find_all(TEXT, "customer") == []


def test_find_all_is_non_overlapping():
    assert find_all("aaaa", "aa") == [0, 2]


def test_find_all_no_match():
    assert find_all(TEXT, "Vendor") == []


def test_occurrence_at_counts_like_find_all():
    assert occurrence_at(TEXT, "Customer", 4) == 1
    assert occurrence_at(TEXT, "Customer", 27) == 2
    assert occurrence_at(TEXT, "Customer", 41) == 3


def test_occurrence_at_returns_none_when_no_occurrence_starts_there():
    assert occurrence_at(TEXT, "Customer", 5) is None
    assert occurrence_at("aaa", "aa", 1) is None  # overlapping position is not counted
