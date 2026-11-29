"""BM25: the standard formula for ranking passages by the words of a query.

Compared with counting matching words, it does two things:
  - rare words count more than common ones ("audit" says more about a
    passage than "agreement", which is in almost every passage);
  - repeating a word has diminishing returns, and long passages don't win
    just by containing more words.

    score(passage) = sum over query words w of
        idf(w) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average_length))

where tf is how often w occurs in the passage. Words are compared in their
normalized form (see app/core/tokenizer.py); there is no stemming, so
"terminate" and "termination" are different words.
"""

import math
from collections import Counter
from collections.abc import Iterable, Sequence

K1 = 1.5  # how quickly repeats stop adding to the score
B = 0.75  # how much long passages are penalized (0 = not at all, 1 = fully)


class BM25:
    """Passages and their word statistics; passages can be added and removed.

    Passage ids are stable: removing one never renumbers the others, so an
    index of many documents can replace one document's passages after an
    edit without recounting the rest.
    """

    def __init__(
        self, passages: Iterable[Sequence[str]] = (), k1: float = K1, b: float = B
    ) -> None:
        """`passages` are the normalized words of each passage, in passage-id order."""
        self.k1 = k1
        self.b = b
        self._counts: list[Counter[str] | None] = []  # None: removed
        self._lengths: list[int] = []
        self._doc_freq: Counter[str] = Counter()
        self._live = 0
        self._total_length = 0
        for words in passages:
            self.add(words)

    def __len__(self) -> int:
        return self._live

    def add(self, words: Sequence[str]) -> int:
        """Add a passage; returns its id."""
        counts = Counter(words)
        self._counts.append(counts)
        self._lengths.append(len(words))
        self._doc_freq.update(counts.keys())
        self._live += 1
        self._total_length += len(words)
        return len(self._counts) - 1

    def remove(self, passage: int) -> None:
        """Remove a passage. Its id is not reused. Does nothing if already removed."""
        counts = self._counts[passage]
        if counts is None:
            return
        self._doc_freq.subtract(counts.keys())
        for word in counts:
            if self._doc_freq[word] <= 0:
                del self._doc_freq[word]
        self._counts[passage] = None
        self._live -= 1
        self._total_length -= self._lengths[passage]

    @property
    def _average(self) -> float:
        return self._total_length / self._live if self._total_length else 1.0

    def idf(self, word: str) -> float:
        """Higher for rarer words; always positive."""
        n, df = self._live, self._doc_freq[word]
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def score(self, query: Sequence[str], passage: int) -> float:
        counts = self._counts[passage]
        if counts is None:
            raise KeyError(f"passage {passage} was removed")
        norm = self.k1 * (1 - self.b + self.b * self._lengths[passage] / self._average)
        total = 0.0
        for word in set(query):
            tf = counts.get(word, 0)
            if tf:
                total += self.idf(word) * tf * (self.k1 + 1) / (tf + norm)
        return total

    def rank(self, query: Sequence[str], passages: Iterable[int]) -> list[int]:
        """The given passages that contain a query word, best first (ties: lower id first)."""
        scored = [(self.score(query, p), p) for p in passages]
        return [p for s, p in sorted(scored, key=lambda x: (-x[0], x[1])) if s > 0]
