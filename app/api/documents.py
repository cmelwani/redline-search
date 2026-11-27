from fastapi import APIRouter, status

from app.core.changes import AppliedChange, Change, RangeTarget, TextTarget
from app.models import (
    AppliedChangeOut,
    ApplyChangesRequest,
    ApplyChangesResponse,
    ChangeIn,
    CreateDocumentRequest,
    DocumentResponse,
    HistoryEntryOut,
    HistoryResponse,
    TextTargetIn,
)
from app.store import Document, store

router = APIRouter(prefix="/documents", tags=["documents"])


# ---------- Converters: engine/store types <-> API models ----------

def to_response(doc: Document) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        version=doc.version,
        text=doc.text,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def to_engine_change(change: ChangeIn) -> Change:
    t = change.target
    if isinstance(t, TextTargetIn):
        target = TextTarget(text=t.text, occurrence=t.occurrence, context=t.context)
    else:
        target = RangeTarget(start=t.start, end=t.end)
    return Change(target=target, replacement=change.replacement)


def to_applied_out(a: AppliedChange) -> AppliedChangeOut:
    return AppliedChangeOut(
        index=a.index,
        start=a.start,
        end=a.end,
        new_start=a.new_start,
        new_end=a.new_end,
        old_text=a.old_text,
        new_text=a.new_text,
    )


# ---------- Routes ----------

@router.post("", status_code=status.HTTP_201_CREATED)
def create_document(body: CreateDocumentRequest) -> DocumentResponse:
    return to_response(store.create(body.text))


@router.get("/{document_id}")
def get_document(document_id: str) -> DocumentResponse:
    return to_response(store.get(document_id))


@router.post("/{document_id}/changes", status_code=status.HTTP_201_CREATED)
def apply_document_changes(document_id: str, body: ApplyChangesRequest) -> ApplyChangesResponse:
    changes = [to_engine_change(c) for c in body.changes]
    doc, result = store.apply(document_id, body.base_version, changes,
                              author=body.author, reason=body.reason)
    return ApplyChangesResponse(
        **to_response(doc).model_dump(),
        applied=[to_applied_out(a) for a in result.applied],
    )


@router.get("/{document_id}/changes")
def get_document_history(document_id: str) -> HistoryResponse:
    entries = store.history(document_id)
    return HistoryResponse(
        id=document_id,
        versions=[
            HistoryEntryOut(
                version=e.version,
                created_at=e.created_at,
                author=e.author,
                reason=e.reason,
                changes=[to_applied_out(a) for a in e.changes],
            )
            for e in entries
        ],
    )