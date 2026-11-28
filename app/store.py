import itertools
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Literal

from app.core.changes import AppliedChange, Change, ChangeResult, apply_changes
from app.core.index import InvertedIndex
from app.core.search import DEFAULT_LIMIT, SearchableDoc, SearchPage, search
from app.errors import DocumentNotFoundError, VersionConflictError

# Who made a version: the redlining agent (through the API) or a person (the UI).
AuthorType = Literal["agent", "human"]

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


def title_of(text: str) -> str:
    """First non-empty line, trimmed and cut to TITLE_MAX_CHARS."""
    for line in text.splitlines():
        line = line.strip()
        if line:
            if len(line) > TITLE_MAX_CHARS:
                return line[: TITLE_MAX_CHARS - 1].rstrip() + "\u2026"
            return line
    return "Untitled"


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

    def create(self, text: str, author: str | None = None) -> Document:
        now = datetime.now(timezone.utc)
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
            self._index.index_document(doc_id, text)
            return self._snapshot(doc)

    def get(self, doc_id: str) -> Document:
        with self._lock:
            return self._snapshot(self._find(doc_id))

    def list_summaries(self) -> list[DocumentSummary]:
        """Every document without its text, most recently updated first."""
        with self._lock:
            summaries = [
                DocumentSummary(
                    id=doc.id,
                    version=doc.version,
                    title=title_of(doc.text),
                    length=len(doc.text),
                    created_at=doc.created_at,
                    updated_at=doc.updated_at,
                    last_change=doc.history[-1] if doc.version > 1 else None,
                )
                # Newest first; reversed() makes ties (same timestamp) newest first too.
                for doc in reversed(list(self._docs.values()))
            ]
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
            if base_version != doc.version:
                raise VersionConflictError(
                    f"Document is at version {doc.version}; "
                    f"the request was based on version {base_version}",
                    details={
                        "currentVersion": doc.version,
                        "baseVersion": base_version,
                    },
                )

            result = apply_changes(doc.text, changes)  # raises before anything is saved

            now = datetime.now(timezone.utc)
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
            self._index.index_document(
                doc.id, doc.text
            )  # rebuild this document's entries
            return self._snapshot(doc), result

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

    # ---------- internal: call with the lock held ----------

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
