"""Neutral facts about exact text, shared by the change and search engine.

Nothing here knows about redlining or search. Both build on these
definitions, so "the n-th occurrence of X" means the same thing everywhere.
"""

from bisect import bisect_left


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
    positions = find_all(text, sub)
    i = bisect_left(positions, start)
    if i < len(positions) and positions[i] == start:
        return i + 1
    return None
