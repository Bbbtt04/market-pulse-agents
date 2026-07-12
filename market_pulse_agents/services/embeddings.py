from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Protocol

import requests

from market_pulse_agents.config.settings import Settings


class EmbeddingProvider(Protocol):
    model: str
    dimensions: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        ...

    def embed_query(self, text: str) -> list[float]:
        ...


class LocalHashEmbeddingProvider:
    """Deterministic Chinese char n-gram vectors for a zero-key local RAG path."""

    def __init__(self, dimensions: int = 384, model: str = "local-char-ngram-v1") -> None:
        if dimensions < 32:
            raise ValueError("Embedding dimensions must be at least 32")
        self.dimensions = dimensions
        self.model = model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        normalized = re.sub(r"\s+", " ", text.strip().lower())
        grams = _character_grams(normalized)
        if not grams:
            return vector
        for gram in grams:
            digest = hashlib.sha256(gram.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] % 2 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector


class OpenAICompatibleEmbeddingProvider:
    def __init__(self, api_key: str, base_url: str, model: str, dimensions: int, timeout_seconds: float = 30.0) -> None:
        if not api_key.strip():
            raise ValueError("EMBEDDING_API_KEY is required")
        if not base_url.strip():
            raise ValueError("EMBEDDING_BASE_URL is required")
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dimensions = dimensions
        self.timeout_seconds = timeout_seconds

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        response = requests.post(
            f"{self.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={"model": self.model, "input": list(texts)},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        vectors = [item["embedding"] for item in sorted(payload.get("data", []), key=lambda item: item.get("index", 0))]
        if len(vectors) != len(texts):
            raise ValueError("Embedding provider returned an unexpected vector count")
        if any(len(vector) != self.dimensions for vector in vectors):
            raise ValueError("Embedding provider returned an unexpected vector dimension")
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    provider = settings.embedding_provider.strip().lower()
    if provider == "local_hash":
        return LocalHashEmbeddingProvider(settings.embedding_dimensions, settings.embedding_model)
    if provider in {"openai", "compatible"}:
        return OpenAICompatibleEmbeddingProvider(
            api_key=settings.embedding_api_key,
            base_url=settings.embedding_base_url,
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
        )
    raise ValueError(f"Unsupported EMBEDDING_PROVIDER '{settings.embedding_provider}'")


def _character_grams(value: str) -> list[str]:
    tokens = re.findall(r"[\u4e00-\u9fff]|[a-z0-9]+", value)
    grams: list[str] = []
    for token in tokens:
        grams.append(token)
        if len(token) > 1:
            grams.extend(token[index : index + 2] for index in range(len(token) - 1))
        if len(token) > 2:
            grams.extend(token[index : index + 3] for index in range(len(token) - 2))
    return grams
