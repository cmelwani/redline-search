from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    StrictInt,
    Tag,
    model_validator,
)
from pydantic.alias_generators import to_camel

from app.core.changes import MAX_CHANGES_PER_BATCH


class ApiModel(BaseModel):
    """Base for all API shapes: snake_case in Python, camelCase in JSON."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class RequestModel(ApiModel):
    """Base for request bodies: unknown fields (e.g. "txt" for "text") are rejected."""

    model_config = ConfigDict(extra="forbid")


# ---------- Documents ----------


class CreateDocumentRequest(RequestModel):
    text: str


class DocumentResponse(ApiModel):
    id: str
    version: int
    text: str
    created_at: datetime
    updated_at: datetime


# ---------- Changes: request ----------

Occurrence = Annotated[StrictInt, Field(ge=1)] | Literal["all"]


class TextTargetIn(RequestModel):
    text: str = Field(min_length=1)
    occurrence: Occurrence | None = None
    context: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def one_way_to_pick(self) -> "TextTargetIn":
        if self.occurrence is not None and self.context is not None:
            raise ValueError("Use either occurrence or context, not both")
        return self


class RangeTargetIn(RequestModel):
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=0)


def target_kind(value: object) -> str:
    """A target that quotes text is a text target; anything else is a range."""
    if isinstance(value, dict):
        return "text" if "text" in value else "range"
    return "text" if isinstance(value, TextTargetIn) else "range"


Target = Annotated[
    Annotated[TextTargetIn, Tag("text")] | Annotated[RangeTargetIn, Tag("range")],
    Discriminator(target_kind),
]


class ChangeIn(RequestModel):
    target: Target
    replacement: str


class ApplyChangesRequest(RequestModel):
    base_version: StrictInt = Field(ge=1)
    changes: list[ChangeIn] = Field(min_length=1, max_length=MAX_CHANGES_PER_BATCH)
    author: str | None = Field(default=None, max_length=200)
    reason: str | None = Field(default=None, max_length=2000)


# ---------- Changes: responses ----------


class AppliedChangeOut(ApiModel):
    index: int
    start: int
    end: int
    new_start: int
    new_end: int
    old_text: str
    new_text: str


class ApplyChangesResponse(DocumentResponse):
    applied: list[AppliedChangeOut]


class HistoryEntryOut(ApiModel):
    version: int
    created_at: datetime
    author: str | None
    reason: str | None
    changes: list[AppliedChangeOut]


class HistoryResponse(ApiModel):
    id: str
    versions: list[HistoryEntryOut]


# ---------- Search ----------


class SearchHitOut(ApiModel):
    document_id: str
    version: int
    matched_text: str
    start: int
    end: int
    occurrence: int | None
    snippet: str
    snippet_start: int


class SearchResponse(ApiModel):
    query: str
    total: int
    limit: int
    offset: int
    hits: list[SearchHitOut]
