from fastapi import APIRouter, status

from app.core.changes import AppliedChange, Change, RangeTarget, TextTarget
from app.errors import AgentMustSuggestError
from app.models import (
    AppliedChangeOut,
    ApplyChangesRequest,
    ApplyChangesResponse,
    ChangeIn,
    CreateDocumentRequest,
    DocumentResponse,
    DocumentSummaryOut,
    HistoryEntryOut,
    HistoryResponse,
    LastChangeOut,
    PendingSuggestionsOut,
    TextTargetIn,
)
from app.store import Document, DocumentSummary, store, title_of

router = APIRouter(prefix="/documents", tags=["documents"])


# ---------- Converters: engine/store types <-> API models ----------


def to_response(doc: Document) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        version=doc.version,
        title=title_of(doc.text),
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


def to_summary_out(s: DocumentSummary) -> DocumentSummaryOut:
    last = s.last_change
    return DocumentSummaryOut(
        id=s.id,
        version=s.version,
        title=s.title,
        length=s.length,
        created_at=s.created_at,
        updated_at=s.updated_at,
        last_change=(
            LastChangeOut(
                version=last.version,
                author=last.author,
                author_type=last.author_type,
                reason=last.reason,
                created_at=last.created_at,
                change_count=len(last.changes),
            )
            if last is not None
            else None
        ),
        pending_suggestions=PendingSuggestionsOut(
            total=s.pending_suggestions, agent=s.pending_agent_suggestions
        ),
    )


# ---------- Routes ----------


@router.get("")
def list_documents() -> list[DocumentSummaryOut]:
    """All documents without their text, most recently updated first."""
    return [to_summary_out(s) for s in store.list_summaries()]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_document(body: CreateDocumentRequest) -> DocumentResponse:
    return to_response(store.create(body.text))


@router.get("/{document_id}")
def get_document(document_id: str) -> DocumentResponse:
    return to_response(store.get(document_id))


@router.post("/{document_id}/changes", status_code=status.HTTP_201_CREATED)
def apply_document_changes(
    document_id: str, body: ApplyChangesRequest
) -> ApplyChangesResponse:
    """Apply a batch of changes directly. Only people may do this.

    Policy, approve before apply: the agent's work never reaches the contract
    without a human accepting it. So an agent's request here is refused (403
    AGENT_MUST_SUGGEST); it must use POST /documents/{id}/suggestions instead.
    An accepted suggestion is still applied credited to the agent, but that
    goes through store.accept_suggestion, not this route.

    The prototype has no authentication, so authorType is asserted by the
    client. In production the agent's identity would come from its API key,
    and this check would be enforced on that identity rather than the field.
    """
    if body.author_type == "agent":
        raise AgentMustSuggestError(
            "The agent cannot change a document directly. Propose the change with "
            f"POST /documents/{document_id}/suggestions; a person accepts or rejects it.",
            details={
                "documentId": document_id,
                "use": f"/documents/{document_id}/suggestions",
            },
        )
    changes = [to_engine_change(c) for c in body.changes]
    doc, result = store.apply(
        document_id,
        body.base_version,
        changes,
        author=body.author,
        reason=body.reason,
        author_type=body.author_type,
    )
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
                author_type=e.author_type,
                reason=e.reason,
                changes=[to_applied_out(a) for a in e.changes],
            )
            for e in entries
        ],
    )
