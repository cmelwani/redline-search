import itertools
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from app.errors import DocumentNotFoundError


@dataclass
class Document:
    id: str
    text: str
    version: int
    created_at: datetime
    updated_at: datetime


# In-memory by design for the prototype; persistent storage is covered in Part II.
class DocumentStore:
    """In-memory document storage. Swappable for a database later."""

    def __init__(self) -> None:
        self._docs: dict[str, Document] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def create(self, text: str) -> Document:
        now = datetime.now(timezone.utc)
        with self._lock:
            doc_id = f"doc_{next(self._ids)}"
            doc = Document(
                id=doc_id, text=text, version=1, created_at=now, updated_at=now
            )
            self._docs[doc_id] = doc
        return doc

    def get(self, doc_id: str) -> Document:
        doc = self._docs.get(doc_id)
        if doc is None:
            raise DocumentNotFoundError(
                f"Document '{doc_id}' not found",
                details={"documentId": doc_id},
            )
        return doc


store = DocumentStore()
