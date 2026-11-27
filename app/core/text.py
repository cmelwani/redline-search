"""Neutral facts about exact text, shared by the change and search engine.

Nothing here knows about redlining or search. Both build on these
definitions, so "the n-th occurrence of X" means the same thing everywhere.
"""

from bisect import bisect_left, bisect_right

from app.core.tokenizer import WORD


def find_all(text: str, sub: str) -> list[int]:
    """Start positions of every exact, case-sensitive, non-overlapping match, left to right."""
    positions = []
    start = text.find(sub)
    while start != -1:
        positions.append(start)
        start = text.find(sub, start + len(sub))
    return positions


def occurrence_at(text: str, sub: str, start: int) -> int | None:
    """Which occurrence (1-based) of `sub` begins at `start`, or None if none does.

    Uses the same counting as find_all, so the answer can be sent back as
    `occurrence` in a change request.
    """
    return occurrence_in(find_all(text, sub), start)


def occurrence_in(positions: list[int], start: int) -> int | None:
    """Like occurrence_at, but with the find_all positions already computed."""
    i = bisect_left(positions, start)
    if i < len(positions) and positions[i] == start:
        return i + 1
    return None


def snippet_bounds(
    text: str, start: int, end: int, positions: list[int], radius: int
) -> tuple[int, int]:
    """Character bounds of a snippet around text[start:end].

    - About `radius` characters on each side.
    - Stops short of the neighbouring occurrences of the same text
      (`positions` = find_all of it), so the snippet contains it exactly once
      and can be sent back as `context` in a change request.
    - Never starts or ends in the middle of a word, and trims outer whitespace.
    """
    length = end - start
    i = bisect_left(positions, start)
    prev_end = positions[i - 1] + length if i > 0 else 0
    j = bisect_right(positions, start)
    next_start = positions[j] if j < len(positions) else len(text)

    lo = min(start, max(prev_end, start - radius))
    hi = max(end, min(next_start, end + radius))

    # Don't cut a word in half: drop the partial word at each edge.
    if 0 < lo < start and _is_word(text[lo - 1]) and _is_word(text[lo]):
        while lo < start and _is_word(text[lo]):
            lo += 1
    if end < hi < len(text) and _is_word(text[hi - 1]) and _is_word(text[hi]):
        while hi > end and _is_word(text[hi - 1]):
            hi -= 1

    while lo < start and text[lo].isspace():
        lo += 1
    while hi > end and text[hi - 1].isspace():
        hi -= 1
    return lo, hi


def _is_word(char: str) -> bool:
    return WORD.match(char) is not None
