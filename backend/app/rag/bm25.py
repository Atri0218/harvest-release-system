import math
import re
from collections import Counter


ALNUM_TOKEN = re.compile(r"[A-Za-z0-9_]+")
CJK_SEQUENCE = re.compile(r"[\u3400-\u9fff]+")


def tokenize(text: str) -> list[str]:
    tokens = [token.lower() for token in ALNUM_TOKEN.findall(text)]
    for sequence in CJK_SEQUENCE.findall(text):
        if len(sequence) == 1:
            tokens.append(sequence)
            continue
        tokens.extend(sequence[index : index + 2] for index in range(len(sequence) - 1))
    return tokens


class BM25Index:
    def __init__(self, documents: list[str], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.documents = documents
        self.k1 = k1
        self.b = b
        self.term_frequencies = [Counter(tokenize(document)) for document in documents]
        self.lengths = [sum(freq.values()) for freq in self.term_frequencies]
        self.average_length = sum(self.lengths) / max(len(self.lengths), 1)
        document_frequency: Counter[str] = Counter()
        for frequencies in self.term_frequencies:
            document_frequency.update(frequencies.keys())
        count = len(documents)
        self.idf = {
            term: math.log(1 + (count - frequency + 0.5) / (frequency + 0.5))
            for term, frequency in document_frequency.items()
        }

    def scores(self, query: str) -> list[float]:
        query_terms = tokenize(query)
        if not query_terms or not self.documents:
            return [0.0] * len(self.documents)
        results: list[float] = []
        for frequencies, length in zip(
            self.term_frequencies,
            self.lengths,
            strict=False,
        ):
            score = 0.0
            normalization = 1 - self.b + self.b * length / max(self.average_length, 1)
            for term in query_terms:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                score += (
                    self.idf.get(term, 0.0)
                    * frequency
                    * (self.k1 + 1)
                    / (frequency + self.k1 * normalization)
                )
            results.append(score)
        return results
