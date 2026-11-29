from typing import Any


class ApiError(Exception):
    """Base class for every error the API returns.

    Renders as { error, code, errorCode, details? }:
    code is the HTTP status, errorCode is the specific reason.
    """

    # Defaults, used if the base class is raised directly or
    # a subclass doesn't override them.
    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "error": self.message,
            "code": self.status_code,
            "errorCode": self.error_code,
        }
        if self.details is not None:
            body["details"] = self.details
        return body


class InvalidPayloadError(ApiError):
    status_code = 400
    error_code = "INVALID_PAYLOAD"


class DocumentNotFoundError(ApiError):
    status_code = 404
    error_code = "DOCUMENT_NOT_FOUND"


class AgentMustSuggestError(ApiError):
    """The agent tried to change a document directly; it may only suggest."""

    status_code = 403
    error_code = "AGENT_MUST_SUGGEST"


class VersionConflictError(ApiError):
    status_code = 409
    error_code = "VERSION_CONFLICT"


class TextNotFoundError(ApiError):
    status_code = 422
    error_code = "TEXT_NOT_FOUND"


class AmbiguousMatchError(ApiError):
    status_code = 422
    error_code = "AMBIGUOUS_MATCH"


class OverlappingChangesError(ApiError):
    status_code = 422
    error_code = "OVERLAPPING_CHANGES"


class InvalidRangeError(ApiError):
    status_code = 422
    error_code = "INVALID_RANGE"


# ---------- Suggestions ----------


class SuggestionNotFoundError(ApiError):
    status_code = 404
    error_code = "SUGGESTION_NOT_FOUND"


class SuggestionNotPendingError(ApiError):
    status_code = 409
    error_code = "SUGGESTION_NOT_PENDING"


class OverlappingSuggestionError(ApiError):
    status_code = 422
    error_code = "OVERLAPPING_SUGGESTION"


# ---------- Questions (app/rag) ----------


class RagUnavailableError(ApiError):
    """Question answering isn't set up: packages or API credentials are missing."""

    status_code = 503
    error_code = "RAG_UNAVAILABLE"


class AnswerFailedError(ApiError):
    """The model gave no usable answer (declined, failed, or replied malformed)."""

    status_code = 502
    error_code = "ANSWER_FAILED"
