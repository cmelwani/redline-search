"""Answer a question about one stored document: search it, then ask Claude.

The heavy parts (the embedding model, about 600 MB) load on the first
question, not at server start, and only if their packages are installed: the
rest of the app runs without them. The index is brought up to date with the
store on every question, so answers always follow the latest edits.
"""

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anthropic

from app.errors import AnswerFailedError, InvalidPayloadError, RagUnavailableError
from app.store import DocumentStore, store, title_of

ROOT = Path(__file__).resolve().parents[2]
VECTOR_CACHE = ROOT / "data" / "cache" / "rag-vectors.sqlite"


@dataclass(frozen=True)
class AskResult:
    document_id: str
    version: int
    question: str
    passages: list[Any]  # app.rag.passages.Passage, best first
    answer: Any  # app.rag.answer.Answer


class AskService:
    def __init__(
        self,
        index: Any,  # app.rag.passages.PassageIndex
        client: Any,  # anthropic.Anthropic, or anything with .beta.messages.create
        documents: DocumentStore = store,
        limit: int | None = None,
        model: str | None = None,
    ) -> None:
        from app.rag.answer import MODEL
        from app.rag.passages import SEARCH_LIMIT

        self.index = index
        self.client = client
        self.documents = documents
        self.limit = limit or SEARCH_LIMIT
        self.model = model or MODEL

    def ask(self, document_id: str, question: str) -> AskResult:
        from app.rag.answer import AnswerError, answer_question

        question = question.strip()
        if not question:
            raise InvalidPayloadError("Question must not be empty")
        self.documents.get(document_id)  # 404 if it doesn't exist
        texts = self.documents.texts()
        self.index.sync(
            {doc_id: (title_of(text), text, v) for doc_id, (text, v) in texts.items()}
        )
        version = self.index.version(document_id)
        passages = self.index.search(document_id, question, self.limit)
        title = title_of(texts[document_id][0])
        try:
            answer = answer_question(self.client, title, question, passages, self.model)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise RagUnavailableError(
                "Question answering needs valid Anthropic API credentials"
                " (set ANTHROPIC_API_KEY).",
                details={"reason": type(e).__name__},
            ) from e
        except anthropic.AnthropicError as e:
            if "api_key" in str(e).lower() or "credential" in str(e).lower():
                raise RagUnavailableError(
                    "Question answering needs Anthropic API credentials"
                    " (set ANTHROPIC_API_KEY).",
                    details={"reason": type(e).__name__},
                ) from e
            raise AnswerFailedError(
                "The answer service failed; try again.",
                details={"reason": type(e).__name__},
            ) from e
        except AnswerError as e:
            raise AnswerFailedError(str(e)) from e
        except TypeError as e:
            # The SDK's way of saying no credentials are configured at all.
            if "authentication method" not in str(e):
                raise
            raise RagUnavailableError(
                "Question answering needs Anthropic API credentials"
                " (set ANTHROPIC_API_KEY).",
                details={"reason": "NoCredentials"},
            ) from e
        return AskResult(document_id, version, question, passages, answer)


_service: AskService | None = None
_service_lock = threading.Lock()


def get_ask_service() -> AskService:
    """The shared service, built on first use (loads the embedding model)."""
    global _service
    with _service_lock:
        if _service is None:
            try:
                from app.rag.passages import PassageIndex
                from app.rag.vectors import SentenceEmbedder

                embedder = SentenceEmbedder(cache_path=VECTOR_CACHE)
            except ImportError as e:
                raise RagUnavailableError(
                    "Question answering needs the packages in requirements-rag.txt"
                    " (pip install -r requirements-rag.txt).",
                    details={"missing": e.name},
                ) from e
            index = PassageIndex(embedder.passages, embedder.queries)
            # REDLINE_ANSWER_MODEL picks the Claude model (default: answer.MODEL).
            model = os.environ.get("REDLINE_ANSWER_MODEL") or None
            _service = AskService(index, anthropic.Anthropic(), model=model)
        return _service
