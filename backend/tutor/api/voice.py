import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, Response, WebSocket, WebSocketDisconnect

from lt_shared.logging import security_event
from tutor.api.deps import CurrentUser, current_user
from tutor.config import get_settings
from tutor.errors import ApiError
from tutor.ratelimit import limiter
from tutor.security import cookie_names, decode_access_token
from tutor.services import chat, voice

logger = logging.getLogger(__name__)
router = APIRouter(tags=["voice"])
IDLE_TIMEOUT_S = 300
MAX_CALL_S = 30 * 60


def _ws_user(ws: WebSocket) -> uuid.UUID | None:
    at_name, _, _ = cookie_names()
    token = ws.cookies.get(at_name)
    return decode_access_token(token) if token else None


@router.websocket("/voice/ws")
async def voice_ws(ws: WebSocket, session_id: uuid.UUID | None = None) -> None:
    """Realtime voice. Auth: access-token cookie + exact Origin (browsers cannot set headers on
    WebSockets, and cookies alone would allow cross-site WebSocket hijacking)."""
    # Accept first, then close with an application code: a close before accept reaches the
    # browser only as a failed handshake (1006), and the SPA needs 4401 to refresh its token.
    await ws.accept()
    origin = (ws.headers.get("origin") or "").rstrip("/")
    if origin != get_settings().public_origin.rstrip("/"):
        security_event("ws_origin_mismatch", origin=origin or None)
        await ws.close(code=4403)
        return
    user_id = _ws_user(ws)
    if user_id is None:
        await ws.close(code=4401)
        return
    try:
        if session_id is None:
            session_id = uuid.UUID((await chat.create_session(user_id, "en", "Voice"))["id"])
        else:
            await chat.ensure_session(user_id, session_id)
    except ApiError:
        await ws.close(code=4404)
        return

    out: asyncio.Queue = asyncio.Queue()
    v, speed = await voice.load_voice_settings(user_id)
    vs = voice.VoiceSession(user_id, session_id, out, v, speed)
    await vs.open()
    vs.send(
        {"type": "ready", "session_id": str(session_id), "max_utterance_bytes": voice.MAX_UTTERANCE_BYTES}
    )

    async def writer() -> None:
        while (item := await out.get()) is not None:
            if isinstance(item, bytes):
                await ws.send_bytes(item)
            else:
                await ws.send_json(item)

    writer_task = asyncio.create_task(writer())
    loop = asyncio.get_running_loop()
    deadline = loop.time() + MAX_CALL_S
    try:
        while loop.time() < deadline:
            try:
                msg = await asyncio.wait_for(ws.receive(), timeout=IDLE_TIMEOUT_S)
            except TimeoutError:
                break
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await vs.on_utterance(msg["bytes"])
            elif msg.get("text") is not None:
                await voice.handle_control(vs, msg["text"])
    except WebSocketDisconnect:
        pass
    finally:
        await vs.close()
        out.put_nowait(None)
        try:
            await asyncio.wait_for(writer_task, timeout=5)
        except Exception:
            writer_task.cancel()
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass  # client already gone


@router.get("/chat/messages/{message_id}/audio")
async def message_audio(message_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> Response:
    """Play an assistant message aloud (synthesized on demand; audio is not stored)."""
    limiter.check(f"tts:{user.id}", limit=30, window_s=60)
    audio, mime = await voice.message_audio(user.id, message_id)
    return Response(audio, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})
