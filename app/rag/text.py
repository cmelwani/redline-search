"""How a chunk and a question are turned into text for search.

Kept free of numpy and model libraries so the retrieval test's word-based
searches (app/eval/retrieval.py) can share it without them.
"""

from app.core.chunks import Chunk
from app.core.tokenizer import query_terms

# Share of a passage's score that comes from keyword search (BM25); the rest
# is meaning (embeddings). Chosen on half the contracts by the retrieval test
# and checked on the other half.
KEYWORD_WEIGHT = 0.2

# Filler words a person types but no keyword search should look for.
FILLER = frozenset(
    [
        "a", "about", "an", "and", "any", "are", "as", "at", "be", "by", "can",
        "do", "does", "for", "from", "has", "have", "how", "if", "in", "is", "it",
        "its", "of", "on", "or", "our", "s", "that", "the", "there", "this", "to",
        "under", "us", "we", "what", "when", "which", "who", "will", "with",
        "without",
    ]
)  # fmt: skip


def searchable_text(title: str, text: str, chunk: Chunk) -> str:
    """What search reads for a chunk: a title/heading line, then the text.

    Layout whitespace is collapsed (CUAD files are full of it). Positions
    always refer to the original text; this string is searched, never shown.
    """
    body = " ".join(text[chunk.start : chunk.end].split())
    header = f"{title} > {chunk.heading}" if chunk.heading else title
    return f"{header}\n{body}"


def keywords(question: str) -> list[str]:
    """The question's words that keyword search looks for."""
    return [w for w in query_terms(question) if w not in FILLER]
