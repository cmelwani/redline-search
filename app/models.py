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
from app.store import AuthorType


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


class LastChangeOut(ApiModel):
    version: int
    author: str | None
    author_type: AuthorType
    reason: str | None
    created_at: datetime
    change_count: int


class DocumentSummaryOut(ApiModel):
    id: str
    version: int
    title: str
    length: int
    created_at: datetime
    updated_at: datetime
    last_change: LastChangeOut | None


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
    """A batch of changes to one version of a document.

    author_type ("authorType" in JSON) says whether the redlining agent or a
    person made the change, so reviewers can tell them apart. It defaults to
    "human": an unlabeled change is treated as one a person must stand behind,
    never silently attributed to the agent.

    The prototype has no authentication, so the client asserts this. In
    production it would come from authentication instead (an agent's API key
    vs a user's session) and the field would be dropped from the request.
    """

    base_version: StrictInt = Field(ge=1)
    changes: list[ChangeIn] = Field(min_length=1, max_length=MAX_CHANGES_PER_BATCH)
    author: str | None = Field(default=None, max_length=200)
    author_type: AuthorType = "human"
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
    author_type: AuthorType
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
