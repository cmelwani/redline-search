"""Ask a question about a document; get an answer that quotes it.

The answer comes only from the document's own clauses: the most relevant
passages are found first (app/rag/passages.py), then Claude answers from them
(app/rag/answer.py). Every citation is real text at the returned positions,
so a UI can highlight it. coverage says how well the document covers the
question: answered, related (only a closely related point), or not_covered.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.models import AskRequest, AskResponse, CitationOut, PassageOut
from app.rag.service import AskResult, AskService, get_ask_service

router = APIRouter(prefix="/documents", tags=["questions"])


@router.post("/{document_id}/ask")
def ask_document(
    document_id: str,
    body: AskRequest,
    service: Annotated[AskService, Depends(get_ask_service)],
) -> AskResponse:
    return to_ask_response(service.ask(document_id, body.question))


def to_ask_response(result: AskResult) -> AskResponse:
    answer = result.answer
    return AskResponse(
        document_id=result.document_id,
        version=result.version,
        question=result.question,
        coverage=answer.coverage,
        found=answer.found,
        answer=answer.text,
        citations=[
            CitationOut(
                passage=c.passage,
                start=c.start,
                end=c.end,
                quote=c.quote,
                heading=c.heading,
            )
            for c in answer.citations
        ],
        passages=[
            PassageOut(
                number=i, start=p.start, end=p.end, heading=p.heading, score=p.score
            )
            for i, p in enumerate(result.passages, start=1)
        ],
        model=answer.model,
    )
