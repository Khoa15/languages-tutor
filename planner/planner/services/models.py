from functools import lru_cache

from lt_shared.gateway import Embedder, ProviderKeys
from planner.config import get_settings


def provider_keys() -> ProviderKeys:
    s = get_settings()
    return ProviderKeys(openrouter=s.openrouter_api_key, nvidia=s.nvidia_api_key, openai=s.openai_api_key,
                        openrouter_deny_data_collection=s.openrouter_deny_data_collection)  # fmt: skip


@lru_cache
def embedder() -> Embedder:
    s = get_settings()
    return Embedder(s.embedding_model, provider_keys(), dim=s.embedding_dim)
