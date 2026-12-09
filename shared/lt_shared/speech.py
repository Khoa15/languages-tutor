"""Speech-to-text and text-to-speech behind the same `provider:model` specs as the gateway.

OpenAI-compatible audio endpoints (/audio/transcriptions, /audio/speech). `mock` (or a missing key)
gives a deterministic transcriber and a short generated WAV so the voice loop works without keys."""

import io
import math
import struct
import wave
from dataclasses import dataclass

import httpx

from lt_shared.gateway import ModelSpec, ProviderKeys, _base_url, parse_spec

MOCK_PREFIX = b"MOCK:"  # tests send "MOCK:<text>" as the utterance to control the transcript
MOCK_DEFAULT_TRANSCRIPT = "Can we practise a short job interview?"


@dataclass
class Transcript:
    text: str
    seconds: float


def wav_seconds(data: bytes) -> float:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except (wave.Error, EOFError):
        return 0.0


def mock_wav(text: str, rate: int = 16000) -> bytes:
    """Quiet tone whose length follows the text (about 0.2 s per word, max 6 s)."""
    secs = min(6.0, max(0.4, 0.2 * len(text.split())))
    n = int(rate * secs)
    frames = bytearray()
    for i in range(n):
        env = min(1.0, i / 800, (n - i) / 800)
        frames += struct.pack("<h", int(1800 * env * math.sin(2 * math.pi * 330 * i / rate)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


class SpeechClient:
    def __init__(self, stt_spec: str, tts_spec: str, keys: ProviderKeys, timeout: float = 30.0):
        self.keys = keys
        self.stt: ModelSpec = parse_spec(stt_spec, keys)
        self.tts: ModelSpec = parse_spec(tts_spec, keys)
        self._http = httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        await self._http.aclose()

    def _headers(self, spec: ModelSpec) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.keys.key_for(spec.provider)}"}

    async def transcribe(self, audio: bytes, filename: str = "utterance.wav") -> Transcript:
        secs = wav_seconds(audio)
        if self.stt.is_mock:
            if audio.startswith(MOCK_PREFIX):
                return Transcript(audio[len(MOCK_PREFIX) :].decode("utf-8", "replace").strip(), secs)
            return Transcript(MOCK_DEFAULT_TRANSCRIPT, secs)
        r = await self._http.post(
            f"{_base_url(self.stt.provider)}/audio/transcriptions",
            headers=self._headers(self.stt),
            files={"file": (filename, audio, "audio/wav")},
            data={"model": self.stt.model, "response_format": "json"},
        )
        r.raise_for_status()
        return Transcript(str(r.json().get("text", "")).strip(), secs)

    async def synthesize(self, text: str, voice: str = "alloy", speed: float = 1.0) -> tuple[bytes, str]:
        """Returns (audio bytes, mime type)."""
        if self.tts.is_mock:
            return mock_wav(text), "audio/wav"
        r = await self._http.post(
            f"{_base_url(self.tts.provider)}/audio/speech",
            headers=self._headers(self.tts),
            json={
                "model": self.tts.model,
                "voice": voice,
                "input": text[:4000],
                "response_format": "mp3",
                "speed": speed,
            },  # fmt: skip
        )
        r.raise_for_status()
        return r.content, "audio/mpeg"
