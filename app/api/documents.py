from fastapi import APIRouter, status

from app.models import CreateDocumentRequest, DocumentResponse
from app.store import Document, store

router = APIRouter(prefix="/documents", tags=["documents"])


def to_response(doc: Document) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        version=doc.version,
        text=doc.text,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_document(body: CreateDocumentRequest) -> DocumentResponse:
    return to_response(store.create(body.text))


@router.get("/{document_id}")
def get_document(document_id: str) -> DocumentResponse:
    return to_response(store.get(document_id))
