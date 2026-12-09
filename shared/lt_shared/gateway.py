"""ModelGateway: the only place that knows about AI providers.

Graphs and services never import provider SDKs. A model is chosen by an env string
`<provider>:<model>` with provider in openrouter | openai | nim | mock. When the provider's
API key is missing the gateway falls back to the deterministic mock (and logs a warning),
so the whole app runs without keys.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx

logger = logging.getLogger(__name__)

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
NIM_BASE = "https://integrate.api.nvidia.com/v1"
OPENAI_BASE = "https://api.openai.com/v1"

Provider = Literal["openrouter", "openai", "nim", "mock"]


@dataclass(frozen=True)
class ProviderKeys:
    openrouter: str = ""
    nvidia: str = ""
    openai: str = ""
    openrouter_deny_data_collection: bool = True

    def key_for(self, provider: str) -> str:
        return {"openrouter": self.openrouter, "nim": self.nvidia, "openai": self.openai}.get(provider, "")


@dataclass(frozen=True)
class ModelSpec:
    provider: Provider
    model: str

    @property
    def is_mock(self) -> bool:
        return self.provider == "mock"


def parse_spec(value: str, keys: ProviderKeys | None = None) -> ModelSpec:
    value = (value or "mock").strip()
    provider, _, model = value.partition(":")
    if provider not in ("openrouter", "openai", "nim", "mock"):
        raise ValueError(f"Unknown model provider in {value!r}")
    spec = ModelSpec(provider, model)  # type: ignore[arg-type]
    if not spec.is_mock and keys is not None and not keys.key_for(provider):
        logger.warning("model_key_missing_using_mock", extra={"extra_fields": {"provider": provider}})
        return ModelSpec("mock", model)
    return spec


def _base_url(provider: str) -> str:
    return {"openrouter": OPENROUTER_BASE, "nim": NIM_BASE, "openai": OPENAI_BASE}[provider]


# ---------------------------------------------------------------------------
# Chat models
# ---------------------------------------------------------------------------


def chat_model(
    spec_value: str,
    keys: ProviderKeys,
    *,
    temperature: float = 0.4,
    timeout: float = 60.0,
    mock_responder: Callable[..., Any] | None = None,
):
    """Return a LangChain chat model for the spec (ChatOpenAI for OpenAI-compatible APIs)."""
    spec = parse_spec(spec_value, keys)
    if spec.is_mock:
        from lt_shared.mock_llm import MockChatModel

        return MockChatModel(responder=mock_responder)
    from langchain_openai import ChatOpenAI

    extra_body: dict[str, Any] = {}
    if spec.provider == "openrouter" and keys.openrouter_deny_data_collection:
        # Only route to providers that neither store nor train on prompts.
        extra_body["provider"] = {"data_collection": "deny"}
    return ChatOpenAI(
        model=spec.model,
        api_key=keys.key_for(spec.provider),
        base_url=_base_url(spec.provider),
        temperature=temperature,
        timeout=timeout,
        max_retries=2,
        streaming=True,
        stream_usage=True,
        extra_body=extra_body or None,
    )


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------

InputType = Literal["query", "passage"]


class Embedder:
    """Async embedder. One collection is bound to one embedding model (no fallback)."""

    def __init__(self, spec_value: str, keys: ProviderKeys, dim: int = 384, timeout: float = 60.0):
        self.spec = parse_spec(spec_value, keys)
        self.keys = keys
        self.dim = dim
        self.timeout = timeout

    @property
    def model_id(self) -> str:
        return f"{self.spec.provider}:{self.spec.model or 'hash'}:{self.dim}"

    async def embed(self, texts: Sequence[str], input_type: InputType) -> list[list[float]]:
        if not texts:
            return []
        if self.spec.is_mock:
            return [hash_embedding(t, self.dim) for t in texts]
        body: dict[str, Any] = {"model": self.spec.model, "input": list(texts), "encoding_format": "float"}
        if self.spec.provider == "nim":
            body["input_type"] = input_type
            body["truncate"] = "END"
            if self.dim:
                body["dimensions"] = self.dim
        elif self.spec.provider == "openai" and self.dim:
            body["dimensions"] = self.dim
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.post(
                f"{_base_url(self.spec.provider)}/embeddings",
                json=body,
                headers={"Authorization": f"Bearer {self.keys.key_for(self.spec.provider)}"},
            )
            r.raise_for_status()
            data = sorted(r.json()["data"], key=lambda d: d["index"])
            return [d["embedding"] for d in data]


_TOKEN_RE = re.compile(r"[a-zA-ZÀ-ỹ0-9']+")
_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "was", "be", "it",
    "that", "this", "with", "as", "at", "by", "i", "you", "we", "what", "how", "do", "does",
}  # fmt: skip


def tokenize(text: str) -> list[str]:
    return [t for t in (w.lower() for w in _TOKEN_RE.findall(text)) if t not in _STOP]


def hash_embedding(text: str, dim: int = 384) -> list[float]:
    """Deterministic bag-of-words + bigram hashing embedding (mock provider).

    Not semantic, but lexical overlap gives sensible retrieval for dev, tests and eval."""
    vec = [0.0] * dim
    tokens = tokenize(text)
    feats = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False)]
    for f in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
        vec[h % dim] += 1.0 if (h >> 63) == 0 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]
