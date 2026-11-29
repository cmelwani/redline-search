"""Keep pending suggestions aligned when the document changes underneath them.

Pure logic: no FastAPI, no storage. A suggestion is a range [start, end) of
the document (empty for a pure insertion) plus its replacement. When a batch
of changes is applied, every pending suggestion is remapped onto the new text
using the batch's AppliedChange list (positions in the OLD text):

  suggestion entirely before a change  -> keeps its position
  suggestion entirely after a change   -> shifts by that change's length delta
  anything else (they overlap)         -> None: the suggestion is outdated,
                                          because the text it proposed to
                                          change is no longer what it read

Boundary rules (touching is not overlapping):
  - A range that ENDS where a change starts is before it; one that STARTS
    where a change ends is after it.
  - An empty insertion exactly at a change's start stays before it (it keeps
    its position); exactly at a change's end it stays after it (it shifts).
    When the change is itself an insertion at that same point, "start" wins:
    the suggestion keeps its position, before the inserted text.
  - An insertion strictly inside a changed range overlaps it (outdated), and
    a change that inserts strictly inside a suggested range overlaps it too.
"""

from collections.abc import Iterable

from app.core.changes import AppliedChange


def spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """Same rule as the change engine's check_overlaps, for two spans in either order.

    Two spans overlap if they share any text, if one is an insertion strictly
    inside the other, or if both are insertions at the same point (the order
    of the two insertions would be ambiguous).
    """
    shares_text = a_start < b_end and b_start < a_end
    same_insertion_point = a_start == a_end == b_start == b_end
    return shares_text or same_insertion_point


def remap_range(
    start: int, end: int, applied: Iterable[AppliedChange]
) -> tuple[int, int] | None:
    """Where [start, end) of the old text sits in the new text, or None if a change overlaps it."""
    shift = 0
    for change in applied:
        if end <= change.start:
            continue  # before this change (touching its start included): unaffected
        if start >= change.end:
            # After this change (touching its end included): moves by its delta.
            shift += (change.new_end - change.new_start) - (change.end - change.start)
            continue
        return None  # overlaps: the text this suggestion read has changed
    return start + shift, end + shift
