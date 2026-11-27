from typing import Annotated

from fastapi import APIRouter, Query

from app.core.search import DEFAULT_LIMIT, MAX_LIMIT, SearchHit, SearchPage
from app.models import SearchHitOut, SearchResponse
from app.store import store

router = APIRouter(tags=["search"])

# Query parameters shared by both routes; bad values become 400 INVALID_PAYLOAD.
QueryText = Annotated[
    str, Query(min_length=1, max_length=1000, description="Words or a phrase")
]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
Offset = Annotated[int, Query(ge=0)]


@router.get("/search")
def search_documents(
    q: QueryText,
    document_ids: Annotated[
        str | None,
        Query(
            alias="documentIds", description="Comma-separated ids; omit to search all"
        ),
    ] = None,
    limit: Limit = DEFAULT_LIMIT,
    offset: Offset = 0,
) -> SearchResponse:
    ids = parse_ids(document_ids) if document_ids is not None else None
    return to_response(store.search(q, ids, limit=limit, offset=offset))


@router.get("/documents/{document_id}/search")
def search_document(
    document_id: str, q: QueryText, limit: Limit = DEFAULT_LIMIT, offset: Offset = 0
) -> SearchResponse:
    return to_response(store.search(q, [document_id], limit=limit, offset=offset))


# ---------- helpers ----------


def parse_ids(raw: str) -> list[str]:
    """ "doc_1, doc_2,,doc_1" -> ["doc_1", "doc_2"]: trimmed, no blanks, no repeats."""
    return list(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))


def to_response(page: SearchPage) -> SearchResponse:
    return SearchResponse(
        query=page.query,
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        hits=[to_hit_out(h) for h in page.hits],
    )


def to_hit_out(h: SearchHit) -> SearchHitOut:
    return SearchHitOut(
        document_id=h.document_id,
        version=h.version,
        matched_text=h.matched_text,
        start=h.start,
        end=h.end,
        occurrence=h.occurrence,
        snippet=h.snippet,
        snippet_start=h.snippet_start,
    )
