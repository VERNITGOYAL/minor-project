"""Pluggable embedding/lexical similarity with an offline-safe default."""

from __future__ import annotations

import math
from collections import Counter
from typing import Iterable, Sequence

import httpx

from app.paperdiff.config import Settings
from app.paperdiff.utils.text import clean_text, tokenize

Vector = dict[str, float]


class EmbeddingService:
    """Produces normalized vectors for semantic/keyword similarity.

    Providers:
      * ``lexical`` (default): TF-IDF style vectors, deterministic and free.
      * ``sentence-transformers``: optional local neural embeddings.
      * ``openai-compatible``: optional configurable embeddings HTTP endpoint.

    Any provider failure degrades to lexical vectors and records a warning;
    discovery never depends on a paid or remote service.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.warnings: list[str] = []
        self.mode = settings.embeddings_provider
        self._model = None
        self._idf: dict[str, float] = {}

    def encode(self, texts: Sequence[str]) -> list[Vector]:
        cleaned = [clean_text(text) for text in texts]
        if not cleaned:
            return []
        if self.mode == "sentence-transformers":
            vectors = self._encode_sentence_transformers(cleaned)
            if vectors is not None:
                return vectors
        if self.mode == "openai-compatible" and self.settings.embeddings_base_url:
            vectors = self._encode_http(cleaned)
            if vectors is not None:
                return vectors
        return self._encode_lexical(cleaned)

    def _encode_lexical(self, texts: Sequence[str]) -> list[Vector]:
        token_lists = [tokenize(text) for text in texts]
        docs = len(token_lists) or 1
        df: Counter[str] = Counter()
        for tokens in token_lists:
            df.update(set(tokens))
        self._idf = {
            term: 1.0 + math.log((1 + docs) / (1 + count)) for term, count in df.items()
        }
        vectors: list[Vector] = []
        for tokens in token_lists:
            tf = Counter(tokens)
            raw = {term: (1 + math.log(count)) * self._idf.get(term, 1.0) for term, count in tf.items()}
            vectors.append(_normalize(raw))
        return vectors

    def _encode_sentence_transformers(self, texts: Sequence[str]) -> list[Vector] | None:
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore
        except Exception as exc:  # optional dependency
            self.warnings.append(
                f"sentence-transformers unavailable ({type(exc).__name__}); using lexical embeddings"
            )
            self.mode = "lexical"
            return None
        try:
            if self._model is None:
                self._model = SentenceTransformer(self.settings.embeddings_model)
            raw_vectors = self._model.encode(list(texts), normalize_embeddings=True)
            return [
                {f"d{i}": float(value) for i, value in enumerate(vector)}
                for vector in raw_vectors
            ]
        except Exception as exc:
            self.warnings.append(
                f"embedding model failed ({type(exc).__name__}); using lexical embeddings"
            )
            self.mode = "lexical"
            return None

    def _encode_http(self, texts: Sequence[str]) -> list[Vector] | None:
        headers = {"Content-Type": "application/json"}
        if self.settings.embeddings_api_key:
            headers["Authorization"] = f"Bearer {self.settings.embeddings_api_key}"
        try:
            response = httpx.post(
                f"{self.settings.embeddings_base_url.rstrip('/')}/embeddings",
                json={"model": self.settings.embeddings_model, "input": list(texts)},
                headers=headers,
                timeout=self.settings.http_timeout,
            )
            response.raise_for_status()
            payload = response.json()
            return [
                {f"d{i}": float(value) for i, value in enumerate(item["embedding"])}
                for item in sorted(payload["data"], key=lambda item: item.get("index", 0))
            ]
        except Exception as exc:
            self.warnings.append(
                f"embeddings endpoint failed ({type(exc).__name__}); using lexical embeddings"
            )
            self.mode = "lexical"
            return None


def _normalize(vector: Vector) -> Vector:
    norm = math.sqrt(sum(value * value for value in vector.values()))
    if not norm:
        return {}
    return {term: value / norm for term, value in vector.items()}


def coverage_score(terms: Iterable[str], documents: Iterable[str]) -> float:
    """Fraction of terms present in the supplied document set (for gap detection)."""
    terms = list(dict.fromkeys(terms))
    if not terms:
        return 0.0
    corpus = " ".join(documents).lower()
    hits = sum(term.lower() in corpus for term in terms)
    return hits / len(terms)
