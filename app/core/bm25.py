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
    def __init__(
        self, passages: Iterable[Sequence[str]], k1: float = K1, b: float = B
    ) -> None:
        """`passages` are the normalized words of each passage, in passage-id order."""
        self.k1 = k1
        self.b = b
        self._counts: list[Counter[str]] = []
        self._lengths: list[int] = []
        self._doc_freq: Counter[str] = Counter()
        for words in passages:
            counts = Counter(words)
            self._counts.append(counts)
            self._lengths.append(len(words))
            self._doc_freq.update(counts.keys())
        total = sum(self._lengths)
        self._average = total / len(self._lengths) if total else 1.0

    def __len__(self) -> int:
        return len(self._counts)

    def idf(self, word: str) -> float:
        """Higher for rarer words; always positive."""
        n, df = len(self._counts), self._doc_freq[word]
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def score(self, query: Sequence[str], passage: int) -> float:
        counts = self._counts[passage]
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
