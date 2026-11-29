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
from app.store import AuthorType, SuggestionStatus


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
    title: str  # display title: first line, all-capitals made readable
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


class PendingSuggestionsOut(ApiModel):
    """How many suggestions wait for review, and how many of those the agent made."""

    total: int
    agent: int


class DocumentSummaryOut(ApiModel):
    id: str
    version: int
    title: str
    length: int
    created_at: datetime
    updated_at: datetime
    last_change: LastChangeOut | None
    pending_suggestions: PendingSuggestionsOut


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
    """A batch of changes to one version of a document, made by a person.

    author_type ("authorType" in JSON) defaults to "human". "agent" is still
    a valid value but is refused with 403 AGENT_MUST_SUGGEST: the agent may
    only suggest (see POST /documents/{id}/suggestions), so its work never
    reaches the contract without a human accepting it.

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


# ---------- Suggestions ----------


class SuggestionIn(RequestModel):
    start: StrictInt = Field(ge=0)
    end: StrictInt = Field(ge=0)
    replacement: str
    note: str | None = Field(default=None, max_length=2000)


class CreateSuggestionsRequest(RequestModel):
    """Suggestions on the CURRENT version. Nothing changes until one is accepted.

    Positions are code points in the version named by base_version, which
    must be the current one. Like a change batch, the suggestions in one
    request must not overlap each other.
    """

    base_version: StrictInt = Field(ge=1)
    suggestions: list[SuggestionIn] = Field(
        min_length=1, max_length=MAX_CHANGES_PER_BATCH
    )
    author: str | None = Field(default=None, max_length=200)
    author_type: AuthorType = "human"


class UpdateSuggestionRequest(RequestModel):
    note: str | None = Field(max_length=2000)  # null or "" clears it


class ResolveSuggestionRequest(RequestModel):
    reviewer: str | None = Field(default=None, max_length=200)


class SuggestionOut(ApiModel):
    id: str
    document_id: str
    start: int
    end: int
    old_text: str
    replacement: str
    note: str | None
    author: str | None
    author_type: AuthorType
    status: SuggestionStatus
    base_version: int
    created_at: datetime
    resolved_at: datetime | None
    resolved_by: str | None


class SuggestionListResponse(ApiModel):
    suggestions: list[SuggestionOut]


class AcceptSuggestionResponse(ApiModel):
    document: DocumentResponse
    suggestion: SuggestionOut


# ---------- Questions ----------


class AskRequest(RequestModel):
    question: str = Field(min_length=1, max_length=1000)


class CitationOut(ApiModel):
    passage: int  # which of `passages` it quotes (1-based)
    start: int  # character span of the quote in the document version answered
    end: int
    quote: str
    heading: str


class PassageOut(ApiModel):
    number: int
    start: int
    end: int
    heading: str
    score: float


class AskResponse(ApiModel):
    document_id: str
    version: int  # the version the answer is about; quotes are positions in it
    question: str
    # answered: the passages answer it. related: they don't, but cover a closely
    # related point (described in `answer`). not_covered: nothing relevant.
    coverage: Literal["answered", "related", "not_covered"]
    found: bool  # coverage == "answered"
    answer: str
    citations: list[CitationOut]
    passages: list[PassageOut]  # what the answer was given to read
    model: str
