from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from functools import lru_cache
from threading import Lock
from typing import Any, Callable, Protocol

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


class Qwen3EmbeddingProvider:
    """Lazy local Qwen3 embedding inference suitable for a single 8 GB GPU."""

    DEFAULT_INSTRUCTION = (
        "Given an A-share market query, retrieve relevant public announcements, "
        "news, market events, and company evidence"
    )

    def __init__(
        self,
        model: str = "Qwen/Qwen3-Embedding-0.6B",
        dimensions: int = 1024,
        *,
        device: str = "auto",
        batch_size: int = 8,
        max_length: int = 4096,
        instruction: str = DEFAULT_INSTRUCTION,
        model_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.model = model
        self.dimensions = dimensions
        self.device = device
        self.batch_size = batch_size
        self.max_length = max_length
        self.instruction = instruction
        self._model_factory = model_factory
        self._backend: Any | None = None
        self._load_lock = Lock()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._encode(list(texts))

    def embed_query(self, text: str) -> list[float]:
        instructed = f"Instruct: {self.instruction}\nQuery: {text.strip()}"
        return self._encode([instructed])[0]

    def _encode(self, texts: list[str]) -> list[list[float]]:
        backend = self._get_backend()
        values = backend.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        vectors = values.tolist() if hasattr(values, "tolist") else list(values)
        vectors = [[float(value) for value in vector] for vector in vectors]
        if any(len(vector) != self.dimensions for vector in vectors):
            raise ValueError(
                f"Qwen3 embedding dimension mismatch: expected {self.dimensions}, "
                f"received {len(vectors[0]) if vectors else 0}"
            )
        return vectors

    def _get_backend(self) -> Any:
        if self._backend is not None:
            return self._backend
        with self._load_lock:
            if self._backend is not None:
                return self._backend
            if self._model_factory is not None:
                self._backend = self._model_factory()
                return self._backend
            try:
                import torch
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "Qwen3 embeddings require the local-rag dependencies. "
                    "Run: pip install -e .[local-rag]"
                ) from exc
            device = self.device
            if device == "auto":
                device = "cuda" if torch.cuda.is_available() else "cpu"
            model_kwargs = {"dtype": torch.float16} if device == "cuda" else {}
            self._backend = SentenceTransformer(self.model, device=device, model_kwargs=model_kwargs)
            self._backend.tokenizer.padding_side = "left"
            self._backend.max_seq_length = self.max_length
        return self._backend


@lru_cache(maxsize=8)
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
    if provider in {"qwen3", "qwen3_local"}:
        return Qwen3EmbeddingProvider(
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            device=settings.embedding_device,
            batch_size=settings.embedding_batch_size,
            max_length=settings.embedding_max_length,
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
