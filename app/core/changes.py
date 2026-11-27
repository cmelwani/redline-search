"""Change engine: apply a batch of text changes to a document's text.

Pure logic: no FastAPI, no storage. Every position refers to the original
text the client read. Nothing is modified; on any error, the caller still
has the original text and can simply not save anything.
"""

from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

from app.errors import (
    AmbiguousMatchError,
    InvalidPayloadError,
    InvalidRangeError,
    OverlappingChangesError,
    TextNotFoundError,
)

MAX_CHANGES_PER_BATCH = 500  # each text target scans the document once; see README
CONTEXT_RADIUS = 30  # characters shown on each side of a match in error details
MAX_MATCHES_IN_ERROR = 10  # keep AMBIGUOUS_MATCH responses small


# ---------- Input types ----------

# Favorable for AI agent to describe loc of change
# Details regarding text trying to be replaced
@dataclass(frozen=True)
class TextTarget:
    text: str
    occurrence: int | Literal["all"] | None = None  # 1-based
    context: str | None = None

# Favorable for UI, human user to mention loc of change
@dataclass(frozen=True)
class RangeTarget:
    start: int
    end: int

# Two options for target location
@dataclass(frozen=True)
class Change:
    target: TextTarget | RangeTarget # WHERE to edit
    replacement: str # WHAT to put there


# ---------- Output types ----------

@dataclass(frozen=True)
class AppliedChange:
    index: int      # position of the change in the request
    start: int      # where it was in the original text
    end: int
    new_start: int  # where it landed in the new text
    new_end: int
    old_text: str
    new_text: str


@dataclass(frozen=True)
class ChangeResult:
    text: str
    applied: list[AppliedChange]


# ---------- Internal type ----------

@dataclass(frozen=True)
class Span:
    """One resolved edit: replace text[start:end] with replacement."""

    index: int
    start: int
    end: int
    replacement: str

# ---------- Public entry point ----------

def apply_changes(text: str, changes: list[Change]) -> ChangeResult:
    if len(changes) > MAX_CHANGES_PER_BATCH:
        raise InvalidPayloadError(
            f"Too many changes: {len(changes)} (max {MAX_CHANGES_PER_BATCH} per request)",
            details={"count": len(changes), "max": MAX_CHANGES_PER_BATCH},
        )

    # 1. Resolve: where exactly does each change apply?
    spans: list[Span] = []
    for index, change in enumerate(changes):
        spans.extend(resolve(text, index, change))

    # 2. Validate: no two edits may touch the same text.
    spans.sort(key=lambda s: (s.start, s.end))
    check_overlaps(spans)

    # 3 + 4. Build the new text in one pass and record what changed.
    return build(text, spans)

# ---------- Step 1: resolve ----------

def resolve(text: str, index: int, change: Change) -> list[Span]:
    target = change.target

    if isinstance(target, RangeTarget):
        if not 0 <= target.start <= target.end <= len(text):
            raise InvalidRangeError(
                f"Range {target.start}-{target.end} is outside the document (length {len(text)})",
                details={"changeIndex": index, "start": target.start,
                         "end": target.end, "length": len(text)},
            )
        return [Span(index, target.start, target.end, change.replacement)]

    positions = find_text_target(text, index, target)
    length = len(target.text)
    return [Span(index, p, p + length, change.replacement) for p in positions]


def find_text_target(text: str, index: int, target: TextTarget) -> list[int]:
    """Return the start position(s) a text target refers to, or raise."""
    if not target.text:
        raise InvalidPayloadError("Target text must not be empty",
                                  details={"changeIndex": index})
    if target.context is not None and target.occurrence is not None:
        raise InvalidPayloadError("Use either occurrence or context, not both",
                                  details={"changeIndex": index})

    positions = find_all(text, target.text)
    if target.context is not None:
        positions = within_context(text, target, positions, index)

    if not positions:
        where = " within the given context" if target.context is not None else ""
        raise TextNotFoundError(f"Text not found{where}: {target.text!r}",
                                details={"changeIndex": index, "text": target.text})

    if target.occurrence == "all":
        return positions

    if target.occurrence is None:
        if len(positions) > 1:
            raise AmbiguousMatchError(
                f"Text appears {len(positions)} times; specify occurrence or context",
                details={"changeIndex": index, "count": len(positions),
                         "matches": describe_matches(text, positions, len(target.text))},
            )
        return positions

    if target.occurrence < 1:
        raise InvalidPayloadError("occurrence must be 1 or greater",
                                  details={"changeIndex": index})
    if target.occurrence > len(positions):
        raise TextNotFoundError(
            f"Occurrence {target.occurrence} requested, but the text appears {len(positions)} times",
            details={"changeIndex": index, "text": target.text, "count": len(positions)},
        )
    return [positions[target.occurrence - 1]]


def find_all(text: str, sub: str) -> list[int]:
    """Start positions of every non-overlapping match, left to right."""
    positions = []
    start = text.find(sub)
    while start != -1:
        positions.append(start)
        start = text.find(sub, start + len(sub))
    return positions


def within_context(text: str, target: TextTarget, positions: list[int], index: int) -> list[int]:
    """Keep only the matches that sit inside a match of the context snippet."""
    context = target.context
    offset = context.find(target.text)
    if offset == -1:
        raise InvalidPayloadError("Context must contain the target text",
                                  details={"changeIndex": index})
    if context.find(target.text, offset + 1) != -1:
        raise InvalidPayloadError("Target text appears more than once in the context",
                                  details={"changeIndex": index})

    candidates = {start + offset for start in find_all(text, context)}
    return [p for p in positions if p in candidates]


def describe_matches(text: str, positions: list[int], length: int) -> list[dict]:
    """Matches with surrounding text, so a client can resend one as context.

    Each context stops short of the neighbouring matches, so it contains the
    target exactly once and is valid to send back as `context`.
    """
    described = []
    for i, p in enumerate(positions[:MAX_MATCHES_IN_ERROR]):
        prev_end = positions[i - 1] + length if i > 0 else 0
        next_start = positions[i + 1] if i + 1 < len(positions) else len(text)
        start = max(prev_end, p - CONTEXT_RADIUS)
        end = min(next_start, p + length + CONTEXT_RADIUS)
        described.append({"occurrence": i + 1, "start": p, "context": text[start:end]})
    return described

# ---------- Step 2: validate ----------

def check_overlaps(spans: list[Span]) -> None:
    """spans must be sorted by (start, end)."""
    for prev, curr in pairwise(spans):
        overlaps = curr.start < prev.end
        inserts_at_same_point = curr.start == curr.end == prev.start == prev.end
        if overlaps or inserts_at_same_point:
            raise OverlappingChangesError(
                "Changes overlap",
                details={"changeIndexes": [prev.index, curr.index],
                         "ranges": [[prev.start, prev.end], [curr.start, curr.end]]},
            )


# ---------- Steps 3 + 4: build and report ----------

def build(text: str, spans: list[Span]) -> ChangeResult:
    """One left-to-right pass: O(len(text) + total replacement length)."""
    pieces: list[str] = []
    applied: list[AppliedChange] = []
    last = 0   # end of the previous span in the original text
    shift = 0  # how far positions have moved in the new text so far

    for span in spans:
        pieces.append(text[last:span.start])  # unchanged text before this edit
        pieces.append(span.replacement)

        new_start = span.start + shift
        applied.append(AppliedChange(
            index=span.index,
            start=span.start,
            end=span.end,
            new_start=new_start,
            new_end=new_start + len(span.replacement),
            old_text=text[span.start:span.end],
            new_text=span.replacement,
        ))

        shift += len(span.replacement) - (span.end - span.start)
        last = span.end

    pieces.append(text[last:])  # unchanged text after the last edit
    applied.sort(key=lambda a: (a.index, a.start))  # request order
    return ChangeResult(text="".join(pieces), applied=applied)