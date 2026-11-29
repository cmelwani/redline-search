import itertools
import re
import threading
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal

from app.core.changes import (
    AppliedChange,
    Change,
    ChangeResult,
    RangeTarget,
    apply_changes,
)
from app.core.index import InvertedIndex
from app.core.search import DEFAULT_LIMIT, SearchableDoc, SearchPage, search
from app.core.suggestions import remap_range, spans_overlap
from app.errors import (
    DocumentNotFoundError,
    InvalidPayloadError,
    OverlappingSuggestionError,
    SuggestionNotFoundError,
    SuggestionNotPendingError,
    VersionConflictError,
)

# Who made a version: a person, or the redlining agent (only via an accepted suggestion).
AuthorType = Literal["agent", "human"]

# pending: waiting for review. accepted: applied as a new version.
# rejected: declined. outdated: the text it read was changed by another edit.
SuggestionStatus = Literal["pending", "accepted", "rejected", "outdated"]


@dataclass(frozen=True)
class HistoryEntry:
    version: int
    created_at: datetime
    author: str | None
    author_type: AuthorType
    reason: str | None
    changes: list[AppliedChange]


@dataclass
class Document:
    id: str
    text: str
    version: int
    created_at: datetime
    updated_at: datetime
    history: list[HistoryEntry] = field(default_factory=list)


@dataclass(frozen=True)
class Suggestion:
    """A proposed change that waits for approval: the document is untouched until accepted.

    start/end are code points in the document's CURRENT version while the
    suggestion is pending (store.apply() keeps them aligned); once it is
    resolved they are frozen where they were at that moment.
    """

    id: str
    document_id: str
    start: int
    end: int
    old_text: str  # text[start:end] when it was made; stays true while pending
    replacement: str
    note: str | None
    author: str | None
    author_type: AuthorType
    created_at: datetime
    base_version: int  # the version it was made on
    status: SuggestionStatus = "pending"
    resolved_at: datetime | None = None
    resolved_by: str | None = None


@dataclass(frozen=True)
class SuggestionDraft:
    """One suggestion in a create request."""

    start: int
    end: int
    replacement: str
    note: str | None = None


TITLE_MAX_CHARS = 80


@dataclass(frozen=True)
class DocumentSummary:
    """What a list of documents shows: everything but the full text."""

    id: str
    version: int
    title: str
    length: int  # in characters (code points), like every position in the API
    created_at: datetime
    updated_at: datetime
    last_change: HistoryEntry | None  # None while the document is at version 1
    pending_suggestions: int = 0
    pending_agent_suggestions: int = 0


def title_of(text: str) -> str:
    """The contract's name for lists and headers, made readable, cut to TITLE_MAX_CHARS.

    Usually the first line ("MASTER SERVICES AGREEMENT"). Contracts filed with
    the SEC often open with exhibit labels, page numbers and confidentiality
    notices instead, so the opening lines are searched, in order:
      1. for a short phrase naming a kind of document ("Supply Agreement");
      2. failing that, for a short heading that isn't boilerplate;
      3. failing that, the first line as it is.
    Only the display title changes; the contract text is never touched.
    """
    # Lazily, so a 10MB document costs the same as a short one (list_summaries
    # computes every title on each call, under the store lock).
    non_empty = (m.group() for m in re.finditer(r".+", text) if m.group().strip())
    lines = list(itertools.islice(non_empty, TITLE_SEARCH_LINES))
    if not lines:
        return "Untitled"
    # Centered title blocks put several pieces on one line, 2+ spaces apart.
    pieces = [p for line in lines for p in re.split(r"\s{2,}", line.strip())]
    title = (
        next((c for c in map(_clean, pieces) if _names_a_document(c)), None)
        or next(filter(None, map(_heading, pieces)), None)
        or lines[0].strip()
    )
    title = readable_title(title)
    if len(title) > TITLE_MAX_CHARS:
        return title[: TITLE_MAX_CHARS - 1].rstrip() + "\u2026"
    return title


TITLE_SEARCH_LINES = 40  # the title is near the top
TITLE_MAX_WORDS = 12  # longer than this is a sentence, not a title

# Ends with the kind of document, maybe numbered ("Statement of Work No. 1") or
# continued ("Agreement and Plan of Merger").
_DOCUMENT_TITLE = re.compile(
    r".*\b(?:agreement|contract|lease|addendum|letter|statement of work)"
    r"(?:\s+no\.?\s*\S+|\s+and\s.+)?",
    re.IGNORECASE,
)
_CAPITAL = re.compile(
    r"[A-Z]"
)  # a title starts with one: not "1.4 ..." or "for the ..."
_EXHIBIT = re.compile(r"\bexhibit\s+[\w.()\-]+\s*", re.IGNORECASE)  # "Exhibit 10.4"
_LABEL = re.compile(r"^(?:execution\s+(?:copy|version)|confidential)\s*", re.IGNORECASE)
_REDACTION = re.compile(r"\[\*+\]|\{\*+\}|\*{3,}")  # [***], {***}, *****
# Where a title runs into the text: "CONSULTING AGREEMENT This Consulting ...",
# "... AGREEMENT (the "Agreement")", "SUPPLY OF PRODUCTS 1.1 Sale of ..."
_TEXT_STARTS = re.compile(
    r"\s*\(|\s+(?:this|dated|by and between|is made|is entered|made and entered)\b"
    r"|\s+\d+(?:\.\d+)+\s",
    re.IGNORECASE,
)
_NOTICE = re.compile(
    r"omitted|confidential treatment|redacted|excluded|filed separately", re.IGNORECASE
)
_PAGE_NUMBER = re.compile(r"[-\s]*(?:\d+|[ivx]+)[-\s]*", re.IGNORECASE)


def _clean(piece: str) -> str:
    """What's left of a piece once labels, redaction marks and following text are cut."""
    piece = _REDACTION.sub("", piece).strip()
    piece = _EXHIBIT.split(piece, maxsplit=1)[-1]  # what follows the exhibit label
    while (stripped := _LABEL.sub("", piece)) != piece:  # labels can repeat
        piece = stripped
    piece = re.sub(r"^this\s+", "", piece, flags=re.IGNORECASE)  # "THIS ... AGREEMENT"
    piece = _TEXT_STARTS.split(piece, maxsplit=1)[0]
    return piece.strip(" .,:;-*")


def _names_a_document(piece: str) -> bool:
    return (
        2 <= len(piece.split()) <= TITLE_MAX_WORDS
        and _CAPITAL.match(piece) is not None
        and _DOCUMENT_TITLE.fullmatch(piece) is not None
    )


def _heading(raw: str) -> str | None:
    """The piece as a fallback title, or None if it is boilerplate or prose.

    The notice check reads the raw piece: cleaning can cut away the word
    that marks a notice ("... PORTIONS OF THIS DOCUMENT HAVE BEEN OMITTED").
    """
    piece = _clean(raw)
    if (
        _NOTICE.search(raw)
        or not 1 <= len(piece.split()) <= TITLE_MAX_WORDS
        or _CAPITAL.match(piece) is None
        or _PAGE_NUMBER.fullmatch(piece)
        or piece.lower().startswith("source:")
    ):
        return None
    return piece


# Contracts usually put the title in capitals ("MASTER SERVICES AGREEMENT").
# In lists and headers that reads as shouting, so an all-capitals title is shown
# in title case. Small words stay lowercase inside a title ("Statement of Work"),
# and common acronyms keep their usual spelling ("SaaS", not "Saas").
SMALL_WORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "but",
    "by",
    "for",
    "in",
    "nor",
    "of",
    "on",
    "or",
    "per",
    "the",
    "to",
    "via",
    "with",
}
ACRONYMS = {
    "API": "API",
    "DPA": "DPA",
    "IP": "IP",
    "LLC": "LLC",
    "LLP": "LLP",
    "MSA": "MSA",
    "NDA": "NDA",
    "SAAS": "SaaS",
    "SLA": "SLA",
    "SOW": "SOW",
    "UK": "UK",
    "US": "US",
    "USA": "USA",
}
_WORD_PARTS = re.compile(r"^(\W*)(.*?)(\W*)$", re.DOTALL)


def readable_title(line: str) -> str:
    """Title-case a line that is entirely in capitals; leave any other line as is."""
    letters = [c for c in line if c.isalpha()]
    if not letters or any(c.islower() for c in letters):
        return line  # mixed case already: the author chose it
    words = line.split(" ")
    return " ".join(
        "-".join(  # hyphenated words: each part ("Non-Disclosure")
            _title_part(part, first=(i == 0 and j == 0), last=(i == len(words) - 1))
            for j, part in enumerate(word.split("-"))
        )
        for i, word in enumerate(words)
    )


def _title_part(part: str, first: bool, last: bool) -> str:
    lead, core, trail = _WORD_PARTS.match(part).groups()  # keep "(", ".", "," around it
    if core.upper() in ACRONYMS:
        core = ACRONYMS[core.upper()]
    elif core.lower() in SMALL_WORDS and not first and not last:
        core = core.lower()
    else:
        core = core[:1].upper() + core[1:].lower()
    return lead + core + trail


# In-memory by design for the prototype; persistent storage is covered in Part II.
class DocumentStore:
    """In-memory document storage. Swappable for a database later.

    Every public method takes the lock and returns a copy, so callers never
    see a document halfway through an update.
    """

    def __init__(self) -> None:
        self._docs: dict[str, Document] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._index = (
            InvertedIndex()
        )  # always matches the latest version of every document
        # document id -> suggestion id -> suggestion (insertion order = creation order)
        self._suggestions: dict[str, dict[str, Suggestion]] = {}
        self._suggestion_ids = itertools.count(1)

    def create(self, text: str, author: str | None = None) -> Document:
        now = datetime.now(UTC)
        with self._lock:
            doc_id = f"doc_{next(self._ids)}"
            doc = Document(
                id=doc_id, text=text, version=1, created_at=now, updated_at=now
            )
            doc.history.append(
                HistoryEntry(
                    version=1,
                    created_at=now,
                    author=author,
                    author_type="human",  # no authorType on create: counts as a person
                    reason="Created",
                    changes=[],
                )
            )
            self._docs[doc_id] = doc
            self._suggestions[doc_id] = {}
            self._index.index_document(doc_id, text)
            return self._snapshot(doc)

    def get(self, doc_id: str) -> Document:
        with self._lock:
            return self._snapshot(self._find(doc_id))

    def texts(self) -> dict[str, tuple[str, int]]:
        """Every document's current text and version, from one consistent state.

        For indexes kept outside the store (app/rag), which compare versions
        to re-index only documents that changed.
        """
        with self._lock:
            return {
                doc_id: (doc.text, doc.version) for doc_id, doc in self._docs.items()
            }

    def list_summaries(self) -> list[DocumentSummary]:
        """Every document without its text, most recently updated first."""
        with self._lock:
            summaries = []
            # Newest first; reversed() makes ties (same timestamp) newest first too.
            for doc in reversed(list(self._docs.values())):
                pending = self._pending(doc.id)
                summaries.append(
                    DocumentSummary(
                        id=doc.id,
                        version=doc.version,
                        title=title_of(doc.text),
                        length=len(doc.text),
                        created_at=doc.created_at,
                        updated_at=doc.updated_at,
                        last_change=doc.history[-1] if doc.version > 1 else None,
                        pending_suggestions=len(pending),
                        pending_agent_suggestions=sum(
                            s.author_type == "agent" for s in pending
                        ),
                    )
                )
        return sorted(summaries, key=lambda s: s.updated_at, reverse=True)

    def history(self, doc_id: str) -> list[HistoryEntry]:
        with self._lock:
            return list(self._find(doc_id).history)

    def apply(
        self,
        doc_id: str,
        base_version: int,
        changes: list[Change],
        author: str | None = None,
        author_type: AuthorType = "human",
        reason: str | None = None,
    ) -> tuple[Document, ChangeResult]:
        """Check the version, run the engine, save: all under one lock.

        Holding the lock from the version check to the save is what prevents
        two clients that both read version N from both writing version N+1.
        """
        with self._lock:
            doc = self._find(doc_id)
            self._check_version(doc, base_version)
            return self._apply_locked(doc, changes, author, author_type, reason)

    # ---------- Suggestions: proposals that wait for approval ----------

    def create_suggestions(
        self,
        doc_id: str,
        base_version: int,
        drafts: list[SuggestionDraft],
        author: str | None = None,
        author_type: AuthorType = "human",
    ) -> list[Suggestion]:
        """Record suggestions on the current version without changing the document."""
        with self._lock:
            doc = self._find(doc_id)
            self._check_version(doc, base_version)
            for i, d in enumerate(drafts):
                if d.start == d.end and d.replacement == "":
                    raise InvalidPayloadError(
                        "A suggestion must change something: give a non-empty range "
                        "or a non-empty replacement",
                        details={"suggestionIndex": i},
                    )
            # Dry run through the change engine: the same INVALID_RANGE and
            # OVERLAPPING_CHANGES errors as an edit. The result is discarded.
            apply_changes(
                doc.text,
                [Change(RangeTarget(d.start, d.end), d.replacement) for d in drafts],
            )
            for i, d in enumerate(drafts):
                for p in self._pending(doc_id):
                    if spans_overlap(d.start, d.end, p.start, p.end):
                        raise OverlappingSuggestionError(
                            f"Suggestion overlaps pending suggestion {p.id}",
                            details={
                                "suggestionIndex": i,
                                "suggestionId": p.id,
                                "range": [d.start, d.end],
                                "pendingRange": [p.start, p.end],
                            },
                        )

            now = datetime.now(UTC)
            created = []
            for d in drafts:
                s = Suggestion(
                    id=f"sug_{next(self._suggestion_ids)}",
                    document_id=doc_id,
                    start=d.start,
                    end=d.end,
                    old_text=doc.text[d.start : d.end],
                    replacement=d.replacement,
                    note=d.note or None,
                    author=author,
                    author_type=author_type,
                    created_at=now,
                    base_version=doc.version,
                )
                self._suggestions[doc_id][s.id] = s
                created.append(s)
            return created

    def list_suggestions(
        self, doc_id: str, status: SuggestionStatus | None = "pending"
    ) -> list[Suggestion]:
        """Suggestions of one document (all statuses if status is None), ordered by start."""
        with self._lock:
            self._find(doc_id)
            found = [
                s
                for s in self._suggestions[doc_id].values()
                if status is None or s.status == status
            ]
        # Stable sort: creation order breaks ties at the same start.
        return sorted(found, key=lambda s: (s.start, s.end))

    def update_suggestion_note(
        self, doc_id: str, suggestion_id: str, note: str | None
    ) -> Suggestion:
        with self._lock:
            s = replace(self._find_suggestion(doc_id, suggestion_id), note=note or None)
            self._suggestions[doc_id][s.id] = s
            return s

    def accept_suggestion(
        self, doc_id: str, suggestion_id: str, reviewer: str | None = None
    ) -> tuple[Document, Suggestion]:
        """Apply a pending suggestion as a new version, credited to whoever suggested it.

        Goes through the same path as any edit, so every other pending
        suggestion is remapped (or marked outdated) automatically.
        """
        with self._lock:
            doc = self._find(doc_id)
            s = self._find_pending(doc_id, suggestion_id)
            snapshot, _ = self._apply_locked(
                doc,
                [Change(RangeTarget(s.start, s.end), s.replacement)],
                author=s.author,
                author_type=s.author_type,
                reason=s.note or "Accepted suggestion",
                accepting=s.id,
            )
            s = self._resolve(s, "accepted", reviewer)
            return snapshot, s

    def reject_suggestion(
        self, doc_id: str, suggestion_id: str, reviewer: str | None = None
    ) -> Suggestion:
        """Decline a suggestion. Outdated ones can be rejected too, to clear them away."""
        with self._lock:
            s = self._find_suggestion(doc_id, suggestion_id)
            if s.status == "outdated":
                return self._resolve(s, "rejected", reviewer)
            s = self._find_pending(doc_id, suggestion_id)
            return self._resolve(s, "rejected", reviewer)

    # ---------- internal: call with the lock held ----------

    @staticmethod
    def _check_version(doc: Document, base_version: int) -> None:
        if base_version != doc.version:
            raise VersionConflictError(
                f"Document is at version {doc.version}; "
                f"the request was based on version {base_version}",
                details={
                    "currentVersion": doc.version,
                    "baseVersion": base_version,
                },
            )

    def _apply_locked(
        self,
        doc: Document,
        changes: list[Change],
        author: str | None,
        author_type: AuthorType,
        reason: str | None,
        accepting: str | None = None,
    ) -> tuple[Document, ChangeResult]:
        """Run the engine, save the new version, remap pending suggestions."""
        result = apply_changes(doc.text, changes)  # raises before anything is saved

        now = datetime.now(UTC)
        doc.text = result.text
        doc.version += 1
        doc.updated_at = now
        doc.history.append(
            HistoryEntry(
                version=doc.version,
                created_at=now,
                author=author,
                author_type=author_type,
                reason=reason,
                changes=result.applied,
            )
        )
        self._index.index_document(doc.id, doc.text)  # rebuild this document's entries
        self._remap_pending(doc.id, result.applied, skip=accepting)
        return self._snapshot(doc), result

    def _remap_pending(
        self, doc_id: str, applied: list[AppliedChange], skip: str | None
    ) -> None:
        """Move every pending suggestion onto the new text, or mark it outdated."""
        ordered = sorted(applied, key=lambda a: (a.start, a.end))
        suggestions = self._suggestions[doc_id]
        for s in self._pending(doc_id):
            if s.id == skip:
                continue
            moved = remap_range(s.start, s.end, ordered)
            if moved is None:
                suggestions[s.id] = replace(s, status="outdated")
            else:
                suggestions[s.id] = replace(s, start=moved[0], end=moved[1])

    def _pending(self, doc_id: str) -> list[Suggestion]:
        return [s for s in self._suggestions[doc_id].values() if s.status == "pending"]

    def _find_suggestion(self, doc_id: str, suggestion_id: str) -> Suggestion:
        self._find(doc_id)
        s = self._suggestions[doc_id].get(suggestion_id)
        if s is None:
            raise SuggestionNotFoundError(
                f"Suggestion '{suggestion_id}' not found on document '{doc_id}'",
                details={"documentId": doc_id, "suggestionId": suggestion_id},
            )
        return s

    def _find_pending(self, doc_id: str, suggestion_id: str) -> Suggestion:
        s = self._find_suggestion(doc_id, suggestion_id)
        if s.status != "pending":
            raise SuggestionNotPendingError(
                f"Suggestion '{suggestion_id}' is {s.status}; only pending suggestions "
                "can be accepted or rejected",
                details={"suggestionId": suggestion_id, "status": s.status},
            )
        return s

    def _resolve(
        self, s: Suggestion, status: SuggestionStatus, reviewer: str | None
    ) -> Suggestion:
        s = replace(
            s,
            status=status,
            resolved_at=datetime.now(UTC),
            resolved_by=reviewer,
        )
        self._suggestions[s.document_id][s.id] = s
        return s

    def search(
        self,
        query: str,
        document_ids: list[str] | None = None,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
    ) -> SearchPage:
        """Search all documents, or only `document_ids`.

        Runs under the lock, so results always match one consistent state of
        the documents: never a document halfway through a change.
        """
        with self._lock:
            if document_ids is None:
                scope = self._docs
            else:
                missing = [d for d in document_ids if d not in self._docs]
                if missing:
                    raise DocumentNotFoundError(
                        f"Document(s) not found: {', '.join(missing)}",
                        details={"documentIds": missing},
                    )
                scope = {d: self._docs[d] for d in document_ids}
            docs = {d: SearchableDoc(doc.text, doc.version) for d, doc in scope.items()}
            return search(self._index, docs, query, limit=limit, offset=offset)

    def _find(self, doc_id: str) -> Document:
        doc = self._docs.get(doc_id)
        if doc is None:
            raise DocumentNotFoundError(
                f"Document '{doc_id}' not found",
                details={"documentId": doc_id},
            )
        return doc

    @staticmethod
    def _snapshot(doc: Document) -> Document:
        return replace(doc, history=list(doc.history))


store = DocumentStore()
