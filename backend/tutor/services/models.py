"""Access to the shared ModelGateway with this service's keys."""

from functools import lru_cache

from lt_shared.gateway import Embedder, ProviderKeys
from tutor.config import get_settings


def provider_keys() -> ProviderKeys:
    s = get_settings()
    return ProviderKeys(
        openrouter=s.openrouter_api_key,
        nvidia=s.nvidia_api_key,
        openai=s.openai_api_key,
        openrouter_deny_data_collection=s.openrouter_deny_data_collection,
    )


@lru_cache
def embedder() -> Embedder:
    s = get_settings()
    return Embedder(s.embedding_model, provider_keys(), dim=s.embedding_dim)


_speech = None


def speech():
    """Shared STT/TTS client (one HTTP pool for the process)."""
    global _speech
    if _speech is None:
        from lt_shared.speech import SpeechClient

        s = get_settings()
        _speech = SpeechClient(s.stt_model, s.tts_model, provider_keys())
    return _speech


async def close_speech() -> None:
    global _speech
    if _speech is not None:
        await _speech.close()
    _speech = None
