"""Suggestions: proposed changes that wait for a reviewer to accept or reject them.

Approve before apply: creating a suggestion never changes the document.
Accepting one applies it through the normal change path (store.apply), as a
new version credited to whoever suggested it.
"""

from typing import Literal

from fastapi import APIRouter, Query, status

from app.api.documents import to_response
from app.models import (
    AcceptSuggestionResponse,
    CreateSuggestionsRequest,
    ResolveSuggestionRequest,
    SuggestionListResponse,
    SuggestionOut,
    UpdateSuggestionRequest,
)
from app.store import Suggestion, SuggestionDraft, store

router = APIRouter(prefix="/documents", tags=["suggestions"])


def to_suggestion_out(s: Suggestion) -> SuggestionOut:
    return SuggestionOut(
        id=s.id,
        document_id=s.document_id,
        start=s.start,
        end=s.end,
        old_text=s.old_text,
        replacement=s.replacement,
        note=s.note,
        author=s.author,
        author_type=s.author_type,
        status=s.status,
        base_version=s.base_version,
        created_at=s.created_at,
        resolved_at=s.resolved_at,
        resolved_by=s.resolved_by,
    )


@router.post("/{document_id}/suggestions", status_code=status.HTTP_201_CREATED)
def create_suggestions(
    document_id: str, body: CreateSuggestionsRequest
) -> SuggestionListResponse:
    created = store.create_suggestions(
        document_id,
        body.base_version,
        [
            SuggestionDraft(
                start=s.start, end=s.end, replacement=s.replacement, note=s.note
            )
            for s in body.suggestions
        ],
        author=body.author,
        author_type=body.author_type,
    )
    return SuggestionListResponse(suggestions=[to_suggestion_out(s) for s in created])


@router.get("/{document_id}/suggestions")
def list_suggestions(
    document_id: str,
    status: Literal["pending", "accepted", "rejected", "outdated", "all"] = Query(
        default="pending"
    ),
) -> SuggestionListResponse:
    found = store.list_suggestions(document_id, None if status == "all" else status)
    return SuggestionListResponse(suggestions=[to_suggestion_out(s) for s in found])


@router.patch("/{document_id}/suggestions/{suggestion_id}")
def update_suggestion(
    document_id: str, suggestion_id: str, body: UpdateSuggestionRequest
) -> SuggestionOut:
    return to_suggestion_out(
        store.update_suggestion_note(document_id, suggestion_id, body.note)
    )


@router.post("/{document_id}/suggestions/{suggestion_id}/accept")
def accept_suggestion(
    document_id: str,
    suggestion_id: str,
    body: ResolveSuggestionRequest | None = None,
) -> AcceptSuggestionResponse:
    doc, s = store.accept_suggestion(
        document_id, suggestion_id, reviewer=body.reviewer if body else None
    )
    return AcceptSuggestionResponse(
        document=to_response(doc), suggestion=to_suggestion_out(s)
    )


@router.post("/{document_id}/suggestions/{suggestion_id}/reject")
def reject_suggestion(
    document_id: str,
    suggestion_id: str,
    body: ResolveSuggestionRequest | None = None,
) -> SuggestionOut:
    return to_suggestion_out(
        store.reject_suggestion(
            document_id, suggestion_id, reviewer=body.reviewer if body else None
        )
    )
