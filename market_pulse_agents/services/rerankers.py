from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from threading import Lock
from typing import Any, Callable, Protocol

from market_pulse_agents.config.settings import Settings


class Reranker(Protocol):
    model: str

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        ...


class Qwen3Reranker:
    DEFAULT_INSTRUCTION = (
        "Given an A-share market query, determine whether the document contains "
        "relevant factual evidence about the company or related market event"
    )

    def __init__(
        self,
        model: str = "Qwen/Qwen3-Reranker-0.6B",
        *,
        device: str = "auto",
        batch_size: int = 4,
        max_length: int = 4096,
        instruction: str = DEFAULT_INSTRUCTION,
        backend_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.model = model
        self.device = device
        self.batch_size = batch_size
        self.max_length = max_length
        self.instruction = instruction
        self._backend_factory = backend_factory
        self._backend: Any | None = None
        self._load_lock = Lock()

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        scores = self._get_backend().score(query, list(documents))
        if len(scores) != len(documents):
            raise ValueError("Reranker returned an unexpected score count")
        return [float(value) for value in scores]

    def _get_backend(self) -> Any:
        if self._backend is not None:
            return self._backend
        with self._load_lock:
            if self._backend is None:
                self._backend = (
                    self._backend_factory()
                    if self._backend_factory is not None
                    else _TransformersQwen3Reranker(
                        self.model,
                        device=self.device,
                        batch_size=self.batch_size,
                        max_length=self.max_length,
                        instruction=self.instruction,
                    )
                )
        return self._backend


class _TransformersQwen3Reranker:
    def __init__(self, model_name: str, *, device: str, batch_size: int, max_length: int, instruction: str) -> None:
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise RuntimeError(
                "Qwen3 reranking requires the local-rag dependencies. "
                "Run: pip install -e .[local-rag]"
            ) from exc

        self.torch = torch
        self.batch_size = batch_size
        self.max_length = max_length
        self.instruction = instruction
        self.device = ("cuda" if torch.cuda.is_available() else "cpu") if device == "auto" else device
        self.tokenizer = AutoTokenizer.from_pretrained(model_name, padding_side="left")
        model_kwargs = {"dtype": torch.float16} if self.device == "cuda" else {}
        self.model = AutoModelForCausalLM.from_pretrained(model_name, **model_kwargs).to(self.device).eval()
        self.true_token_id = self.tokenizer.convert_tokens_to_ids("yes")
        self.false_token_id = self.tokenizer.convert_tokens_to_ids("no")
        prefix = (
            '<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and '
            'the Instruct provided. The answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n'
        )
        suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
        self.prefix_tokens = self.tokenizer.encode(prefix, add_special_tokens=False)
        self.suffix_tokens = self.tokenizer.encode(suffix, add_special_tokens=False)

    def score(self, query: str, documents: list[str]) -> list[float]:
        scores: list[float] = []
        pairs = [
            f"<Instruct>: {self.instruction}\n<Query>: {query}\n<Document>: {document}"
            for document in documents
        ]
        for start in range(0, len(pairs), self.batch_size):
            batch = pairs[start : start + self.batch_size]
            tokenized = self.tokenizer(
                batch,
                padding=False,
                truncation="longest_first",
                max_length=self.max_length - len(self.prefix_tokens) - len(self.suffix_tokens),
                return_attention_mask=False,
            )
            tokenized["input_ids"] = [self.prefix_tokens + ids + self.suffix_tokens for ids in tokenized["input_ids"]]
            inputs = self.tokenizer.pad(tokenized, padding=True, return_tensors="pt")
            inputs = {key: value.to(self.device) for key, value in inputs.items()}
            with self.torch.no_grad():
                logits = self.model(**inputs).logits[:, -1, :]
                binary_logits = self.torch.stack(
                    [logits[:, self.false_token_id], logits[:, self.true_token_id]], dim=1
                )
                scores.extend(self.torch.softmax(binary_logits, dim=1)[:, 1].float().cpu().tolist())
        return scores


@lru_cache(maxsize=8)
def create_reranker(settings: Settings) -> Reranker | None:
    provider = settings.reranker_provider.strip().lower()
    if provider in {"", "none", "disabled"}:
        return None
    if provider in {"qwen3", "qwen3_local"}:
        return Qwen3Reranker(
            model=settings.reranker_model,
            device=settings.reranker_device,
            batch_size=settings.reranker_batch_size,
            max_length=settings.reranker_max_length,
        )
    raise ValueError(f"Unsupported RERANKER_PROVIDER '{settings.reranker_provider}'")
