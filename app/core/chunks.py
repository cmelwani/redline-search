"""Split a document into overlapping passages ("chunks") for retrieval.

Fixed-size windows that end at a sentence break where possible. A chunk is
only a character span (start, end) of the original text: nothing is copied
or cleaned up, so a chunk can be shown, highlighted, or turned into an edit
with the same positions as everything else in app/core.

Rules, for a target size of 1,000 characters:
  - a chunk ends at the last sentence break (". ", "; ", "? ", "! ", also
    after a closing quote or bracket) in its final 200 characters;
  - if there is none, at the last whitespace there; never in the middle of a
    word unless a single word is longer than that;
  - the next chunk starts about 150 characters before the previous one ended,
    at the start of a word, so a sentence on a boundary is whole in one of them;
  - chunks never start or end with whitespace.
"""

import re
from typing import NamedTuple

DEFAULT_SIZE = 1000
DEFAULT_OVERLAP = 150
DEFAULT_LOOKBACK = 200

SENTENCE_END = re.compile(r"[.;?!][\"')\]”’]*(?=\s)")
WHITESPACE = re.compile(r"\s")


def chunk_spans(
    text: str,
    size: int = DEFAULT_SIZE,
    overlap: int = DEFAULT_OVERLAP,
    lookback: int | None = None,
) -> list[tuple[int, int]]:
    """Character spans of the chunks of `text`, in order.

    `lookback` (default: a fifth of `size`) is how far back from the size
    limit to look for a place to end a chunk.
    """
    if lookback is None:
        lookback = max(1, size * DEFAULT_LOOKBACK // DEFAULT_SIZE)
    if not 0 <= overlap < size or not 0 < lookback <= size:
        raise ValueError("need 0 <= overlap < size and 0 < lookback <= size")

    spans: list[tuple[int, int]] = []
    start = _skip_space(text, 0)
    while start < len(text):
        limit = start + size
        if limit >= len(text):
            cut, split_word = len(text), False
        else:
            cut, split_word = _cut(text, max(start + 1, limit - lookback), limit)
        end = _trim_end(text, start, cut)
        if end > start:
            spans.append((start, end))
        if cut >= len(text):
            break
        if split_word:
            start = max(end - overlap, start + 1)  # the rest of the word comes next
        else:
            start = max(_word_start(text, end - overlap), start + 1)
        start = _skip_space(text, start)
    return spans


def _cut(text: str, lo: int, limit: int) -> tuple[int, bool]:
    """Where to end a chunk that may not go past `limit`, and whether it splits a word."""
    breaks = [m for m in SENTENCE_END.finditer(text, lo, limit + 1) if m.end() <= limit]
    if breaks:
        return breaks[-1].end(), False
    spaces = list(WHITESPACE.finditer(text, lo, limit))
    if spaces:
        return spaces[-1].start(), False
    return limit, True  # one word longer than the lookback: cut it


def _trim_end(text: str, start: int, end: int) -> int:
    while end > start and text[end - 1].isspace():
        end -= 1
    return end


def _skip_space(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def _word_start(text: str, i: int) -> int:
    """The first position at or after i that does not split a word."""
    i = max(i, 0)
    if 0 < i < len(text) and not text[i - 1].isspace() and not text[i].isspace():
        space = WHITESPACE.search(text, i)
        return space.start() if space else len(text)
    return i


# ---------- Clause-aware chunks ----------

# A clause heading at the start of a line: "1.  APPOINTMENT", "2.1 Term.",
# "12. Governing Law.", "Section 4.2 ...", "ARTICLE IV". A bare number needs a
# dot ("10 Units" in a table is not a heading), and the heading must be
# followed by a capital letter, an opening bracket or an opening quote.
HEADING = re.compile(
    r"^[ \t]*(?P<number>(?:ARTICLE|Article|SECTION|Section)[ \t]+(?:[IVXLC]+|\d{1,2})"
    r"(?:\.\d{1,2})*\.?|\d{1,2}\.(?:\d{1,2}\.?){0,3})(?=\s+[A-Z(\"“])",
    re.MULTILINE,
)
MIN_HEADINGS = 3  # fewer than this: treat the document as unnumbered
MIN_CLAUSE = 120  # shorter clauses (often a heading alone) join the next one
MAX_LABEL = 80  # characters of a heading kept as the chunk's label


class Chunk(NamedTuple):
    start: int
    end: int
    heading: str  # e.g. "15. TERM OF AGREEMENT AND TERMINATION", or "" if none


def clause_chunks(
    text: str, size: int = DEFAULT_SIZE, overlap: int = DEFAULT_OVERLAP
) -> list[Chunk]:
    """Chunks that follow the document's numbered clauses.

    Each clause (a heading up to the next heading) is one chunk. A clause
    longer than `size` is split by chunk_spans, and every piece keeps the
    clause's heading. A clause shorter than MIN_CLAUSE (often a heading on its own) joins
    the next one, and the chunk carries both headings.
    Subclause headings ("4.2") are labelled with their clause ("4. PRICES >
    4.2 Taxes"). Text before the first heading is chunked as "Opening".
    Documents with fewer than MIN_HEADINGS headings fall back to chunk_spans
    with no headings.
    """
    headings = list(HEADING.finditer(text))
    if len(headings) < MIN_HEADINGS:
        return [Chunk(s, e, "") for s, e in chunk_spans(text, size, overlap)]

    # (start, end, label) for the opening text and every clause
    sections: list[tuple[int, int, str]] = [(0, headings[0].start(), "Opening")]
    parent = ""  # label of the latest top-level clause
    for i, match in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        label = _label(text, match.start())
        if _is_top_level(match.group("number")):
            parent = label
        elif parent and _same_clause(parent, match.group("number")):
            label = f"{parent} > {label}"
        sections.append((match.start(), end, label))

    chunks: list[Chunk] = []
    pending: tuple[int, str] | None = None  # short text waiting to join the next clause
    for start, end, label in sections:
        if not text[start:end].strip():
            continue  # e.g. no opening text before the first heading
        if pending is not None:
            start, label = pending[0], _join(pending[1], label)
            pending = None
        if len(text[start:end].strip()) < MIN_CLAUSE and end < len(text):
            pending = (start, label)
            continue
        for s, e in chunk_spans(text[start:end], size, overlap):
            chunks.append(Chunk(start + s, start + e, label))
    if pending is not None:  # short text at the very end
        for s, e in chunk_spans(text[pending[0] :], size, overlap):
            chunks.append(Chunk(pending[0] + s, pending[0] + e, pending[1]))
    return chunks


def _join(first: str, second: str) -> str:
    """Label of a short clause merged with the next: both headings, so neither is lost."""
    if first == "Opening":
        return second
    if second.startswith(first):  # "4. PRICES" + "4. PRICES > 4.1 Price List"
        return second
    return f"{first} / {second}"


def _label(text: str, start: int) -> str:
    """The heading's line, whitespace collapsed, cut at its first sentence end."""
    line_end = text.find("\n", start)
    line = text[start : line_end if line_end != -1 else len(text)]
    words = " ".join(line.split())
    first = SENTENCE_END.search(words + " ", 4)  # skip the "12." of the number
    if first:
        words = words[: first.end()]
    return words[:MAX_LABEL].rstrip()


def _is_top_level(number: str) -> bool:
    """ "4." and "ARTICLE IV" are top level; "4.2" and "Section 4.2" are not."""
    digits = number.rstrip(".").split()[-1]
    return "." not in digits


def _same_clause(parent: str, number: str) -> bool:
    """Whether subclause `number` ("4.2") belongs to the clause labelled `parent`."""
    sub = number.rstrip(".").split()[-1].split(".")[0]
    top = parent.split()[0].rstrip(".")
    if top.upper() in ("ARTICLE", "SECTION") and len(parent.split()) > 1:
        top = parent.split()[1].rstrip(".")
    return sub == top
