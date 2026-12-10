"""Realtime voice loop over one WebSocket (MVP; LiveKit later).

Browser VAD (Silero) cuts the microphone stream into utterances and sends each one as a WAV
binary frame. Per utterance: STT -> the same Tutor graph as chat (modality=voice) -> sentence-by-
sentence TTS streamed back in order. Barge-in (VAD detects speech while the tutor talks, or a new
utterance arrives) cancels the running turn and the pending audio; the partial answer is saved
with interrupted=true by chat.run_turn. Raw audio is never written to disk or the database."""

import asyncio
import json
import logging
import re
import time
import uuid
from typing import Any

from sqlalchemy import text

from tutor.db import user_session
from tutor.errors import ApiError
from tutor.ratelimit import limiter
from tutor.services import chat
from tutor.services.models import speech
from tutor.services.usage import record_usage

logger = logging.getLogger(__name__)
MAX_UTTERANCE_BYTES = 2 * 1024 * 1024  # ~60 s of 16 kHz 16-bit mono WAV
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
MIN_SENTENCE_CHARS = 12

Outgoing = asyncio.Queue  # items: dict (JSON frame) or bytes (audio frame); one writer drains it in order


def split_sentences(buffer: str) -> tuple[list[str], str]:
    """Return complete sentences (long enough to speak naturally) and the remaining tail."""
    parts = SENTENCE_END.split(buffer)
    if len(parts) == 1:
        return [], buffer
    done, tail = parts[:-1], parts[-1]
    out, acc = [], ""
    for p in done:
        acc = f"{acc} {p}".strip() if acc else p.strip()
        if len(acc) >= MIN_SENTENCE_CHARS:
            out.append(acc)
            acc = ""
    if acc:
        tail = f"{acc} {tail}".strip()
    return out, tail


class VoiceSession:
    def __init__(self, user_id: uuid.UUID, chat_session_id: uuid.UUID, out: Outgoing, voice: str = "alloy",
                 speed: float = 1.0):  # fmt: skip
        self.user_id, self.chat_session_id, self.out = user_id, chat_session_id, out
        self.turn_no = 0
        self.voice, self.speed = voice, speed
        self.turn: asyncio.Task | None = None
        self.id: uuid.UUID | None = None
        self.metrics: dict[str, list[float]] = {"stt": [], "first_token": [], "first_audio": []}
        self.utterances = self.barge_ins = 0
        self.audio_in = 0.0

    def send(self, msg: dict, turn: int | None = None) -> None:
        self.out.put_nowait(msg if turn is None else {**msg, "turn": turn})

    async def open(self) -> None:
        async with user_session(self.user_id) as s:
            self.id = (
                await s.execute(
                    text(
                        "INSERT INTO voice_sessions (user_id, chat_session_id) VALUES (:u, :c) RETURNING id"
                    ),
                    {"u": self.user_id, "c": self.chat_session_id},
                )
            ).scalar_one()

    async def close(self) -> None:
        await self.interrupt(count=False)

        def avg(k: str) -> int | None:
            v = self.metrics[k]
            return int(sum(v) / len(v)) if v else None

        if self.id is None:
            return
        try:
            async with user_session(self.user_id) as s:
                await s.execute(
                    text("UPDATE voice_sessions SET ended_at = now(), utterances = :n, barge_ins = :b, "
                         "audio_in_seconds = :a, stt_ms_avg = :s, first_token_ms_avg = :t, first_audio_ms_avg = :f "
                         "WHERE id = :id"),
                    {"n": self.utterances, "b": self.barge_ins, "a": self.audio_in, "s": avg("stt"),
                     "t": avg("first_token"), "f": avg("first_audio"), "id": self.id},
                )  # fmt: skip
        except Exception:  # the user may have deleted the account mid-call
            logger.warning("voice_session_close_failed", exc_info=True)

    async def interrupt(self, count: bool = True) -> bool:
        """Barge-in: stop the tutor (LLM + pending TTS). Returns True if something was running."""
        t = self.turn
        if t is None or t.done():
            return False
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        if count:
            self.barge_ins += 1
            self.send({"type": "interrupted"}, self.turn_no)
        return True

    async def on_utterance(self, audio: bytes) -> None:
        if len(audio) > MAX_UTTERANCE_BYTES:
            self.send(
                {"type": "error", "code": "utterance_too_long", "message": "Please speak in shorter turns"}
            )
            return
        try:
            limiter.check(f"voice:{self.user_id}", limit=30, window_s=60)
        except ApiError as exc:
            self.send({"type": "error", "code": exc.code, "message": exc.message})
            return
        await self.interrupt()  # speaking over the tutor counts as barge-in
        self.turn_no += 1
        self.turn = asyncio.create_task(self._turn(audio, time.perf_counter(), self.turn_no))

    async def _turn(self, audio: bytes, t0: float, turn: int) -> None:
        sp = speech()
        try:
            tr = await sp.transcribe(audio)
        except Exception:
            logger.warning("stt_failed", exc_info=True)
            self.send(
                {"type": "error", "code": "stt_failed", "message": "Could not understand the audio"}, turn
            )
            return
        stt_ms = (time.perf_counter() - t0) * 1000
        self.metrics["stt"].append(stt_ms)
        self.utterances += 1
        self.audio_in += tr.seconds
        await record_usage(
            self.user_id, "stt", sp.stt.provider, sp.stt.model or "mock", audio_seconds=tr.seconds
        )
        if not tr.text:
            self.send({"type": "transcript", "text": "", "empty": True}, turn)
            return
        self.send({"type": "transcript", "text": tr.text}, turn)

        tts_queue: asyncio.Queue[asyncio.Task | None] = asyncio.Queue()
        lat: dict[str, Any] = {"stt_ms": round(stt_ms)}
        buffer = ""
        seq = 0

        def speak(sentence: str) -> None:
            nonlocal seq
            seq += 1
            tts_queue.put_nowait(asyncio.create_task(self._synth(seq, sentence)))  # synthesis runs ahead

        def emit(event: str, data: dict) -> None:
            nonlocal buffer
            if event == "token":
                if "first_token_ms" not in lat:
                    lat["first_token_ms"] = round((time.perf_counter() - t0) * 1000)
                buffer += data["text"]
                sentences, buffer = split_sentences(buffer)
                for s in sentences:
                    speak(s)
            if event == "card":
                # Interactive cards end the turn without text: read the opening line / question aloud.
                spoken = data.get("opening_line") or data.get("prompt")
                if spoken:
                    speak(str(spoken))
            if event == "done":
                return  # sent after the audio below
            self.send({"type": event, **data}, turn)

        sender = asyncio.create_task(self._send_audio(tts_queue, lat, t0, turn))
        try:
            saved = await chat.run_turn(self.user_id, self.chat_session_id, tr.text, emit, modality="voice")
            if buffer.strip():
                speak(buffer.strip())
            tts_queue.put_nowait(None)
            await sender
            if "first_token_ms" in lat:
                self.metrics["first_token"].append(lat["first_token_ms"])
            if "first_audio_ms" in lat:
                self.metrics["first_audio"].append(lat["first_audio_ms"])
            self.send(
                {"type": "turn_done", "message_id": saved["id"] if saved else None, "latency": lat}, turn
            )
        except asyncio.CancelledError:
            sender.cancel()
            while not tts_queue.empty():
                t = tts_queue.get_nowait()
                if t:
                    t.cancel()
            raise
        except ApiError as exc:
            sender.cancel()
            self.send({"type": "error", "code": exc.code, "message": exc.message}, turn)
        except Exception:
            sender.cancel()
            logger.exception("voice_turn_failed")
            self.send({"type": "error", "code": "tutor_error", "message": "The tutor could not answer"}, turn)

    async def _synth(self, seq: int, sentence: str) -> tuple[int, str, bytes, str]:
        sp = speech()
        audio, mime = await sp.synthesize(sentence, self.voice, self.speed)
        await record_usage(
            self.user_id, "tts", sp.tts.provider, sp.tts.model or "mock", input_tokens=len(sentence)
        )
        return seq, sentence, audio, mime

    async def _send_audio(self, q: asyncio.Queue, lat: dict, t0: float, turn: int) -> None:
        """Send synthesized sentences strictly in order (synthesis itself runs ahead in parallel)."""
        pending: list[asyncio.Task] = []
        try:
            while (task := await q.get()) is not None:
                pending.append(task)
                try:
                    seq, sentence, audio, mime = await task
                except Exception:
                    logger.warning("tts_failed", exc_info=True)
                    self.send({"type": "tts_error"}, turn)
                    continue
                if "first_audio_ms" not in lat:
                    lat["first_audio_ms"] = round((time.perf_counter() - t0) * 1000)
                self.send(
                    {"type": "audio", "seq": seq, "mime": mime, "text": sentence, "bytes": len(audio)}, turn
                )
                self.out.put_nowait(audio)
        finally:
            for t in pending:
                t.cancel()


async def handle_control(vs: VoiceSession, raw: str) -> None:
    try:
        msg = json.loads(raw)
    except ValueError:
        return
    kind = msg.get("type")
    if kind == "barge_in":
        await vs.interrupt()
    elif kind == "ping":
        vs.send({"type": "pong"})


async def load_voice_settings(user_id) -> tuple[str, float]:
    async with user_session(user_id) as s:
        r = (await s.execute(text("SELECT voice, speed FROM voice_settings"))).first()
    return (r.voice, float(r.speed)) if r else ("alloy", 1.0)


async def message_audio(user_id, message_id: uuid.UUID) -> tuple[bytes, str]:
    """Re-synthesize an assistant message on demand (audio is not stored)."""
    async with user_session(user_id) as s:
        r = (await s.execute(text("SELECT content FROM chat_messages WHERE id = :id AND role = 'assistant'"),
                             {"id": message_id})).first()  # fmt: skip
    if r is None or not r.content:
        from tutor.errors import not_found

        raise not_found("message")
    voice, speed = await load_voice_settings(user_id)
    sp = speech()
    plain = re.sub(r"[*_`#>]", "", r.content)[:4000]
    audio, mime = await sp.synthesize(plain, voice, speed)
    await record_usage(user_id, "tts", sp.tts.provider, sp.tts.model or "mock", input_tokens=len(plain))
    return audio, mime
