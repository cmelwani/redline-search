from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    """Base for all API shapes: snake_case in Python, camelCase in JSON."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class CreateDocumentRequest(ApiModel):
    # Reject unknown fields (e.g. "txt" instead of "text") instead of silently ignoring them.
    # json requests formatted incorrectly are rejected with an error
    model_config = ConfigDict(extra="forbid")

    text: str


# data structure to hold doc response
class DocumentResponse(ApiModel):
    id: str
    version: int
    text: str
    created_at: datetime
    updated_at: datetime
