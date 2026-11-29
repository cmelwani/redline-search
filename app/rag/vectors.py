"""Embedding model for passages and questions, with passage vectors cached by text.

The cache is a small SQLite file keyed by model + text, so a chunk is embedded
once ever: re-indexing a document after an edit only embeds the chunks whose
text changed, and restarting the server costs nothing.
"""

import hashlib
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import numpy as np

# ModernBERT fine-tuned on synthetic legal question/passage pairs (court
# opinions). Apache 2.0, about 600 MB; loads without running code from its
# repository (standard architecture, weights in safetensors). Needs no prefixes.
# Chosen by the retrieval test over bge-small-en-v1.5 and the general model it
# was fine-tuned from (nomic-ai/modernbert-embed-base).
MODEL = "AdamLucek/ModernBERT-embed-base-legal-MRL"


class SentenceEmbedder:
    def __init__(
        self,
        model: str = MODEL,
        cache_path: Path | None = None,
        query_prefix: str = "",
        passage_prefix: str = "",
        batch_size: int = 64,
    ) -> None:
        from sentence_transformers import SentenceTransformer  # slow import

        self.name = model
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self.batch_size = batch_size
        self.model = SentenceTransformer(model)
        self.cache = VectorCache(cache_path) if cache_path else None

    def passages(self, texts: Sequence[str]) -> np.ndarray:
        """One unit-length vector per passage, from the cache where possible."""
        texts = [self.passage_prefix + t for t in texts]
        if self.cache is None:
            return self._encode(texts)
        keys = [self.key(t) for t in texts]
        found = self.cache.get(keys)
        missing = [i for i, key in enumerate(keys) if key not in found]
        if missing:
            vectors = self._encode([texts[i] for i in missing])
            self.cache.put({keys[i]: v for i, v in zip(missing, vectors)})
            found.update({keys[i]: v for i, v in zip(missing, vectors)})
        return np.stack([found[key] for key in keys])

    def queries(self, texts: Sequence[str]) -> np.ndarray:
        return self._encode([self.query_prefix + t for t in texts])

    def key(self, text: str) -> str:
        """Cache key of a passage text (prefix already applied)."""
        return hashlib.sha256(f"{self.name}\0{text}".encode()).hexdigest()

    def _encode(self, texts: Sequence[str]) -> np.ndarray:
        vectors = self.model.encode(
            list(texts),
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return vectors.astype(np.float32)


class VectorCache:
    """key -> float32 vector, in one SQLite file. Safe to share between threads."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        with self._connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB)"
            )

    def get(self, keys: Sequence[str]) -> dict[str, np.ndarray]:
        found: dict[str, np.ndarray] = {}
        with self._lock, self._connect() as db:
            for start in range(0, len(keys), 500):  # SQLite's parameter limit
                batch = list(keys[start : start + 500])
                marks = ",".join("?" * len(batch))
                rows = db.execute(
                    f"SELECT key, vector FROM vectors WHERE key IN ({marks})", batch
                )
                for key, blob in rows:
                    found[key] = np.frombuffer(blob, dtype=np.float32).copy()
        return found

    def put(self, vectors: dict[str, np.ndarray]) -> None:
        with self._lock, self._connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO vectors (key, vector) VALUES (?, ?)",
                [
                    (k, np.asarray(v, dtype=np.float32).tobytes())
                    for k, v in vectors.items()
                ],
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A connection that commits on success, rolls back on error, then closes."""
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()
