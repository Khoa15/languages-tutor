"""Step 7: realtime voice over WebSocket (mock STT/TTS), barge-in, auth and origin checks."""

import asyncio
import json

from httpx import AsyncClient
from httpx_ws import WebSocketDisconnect, aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport

from tutor.services.voice import split_sentences

ORIGIN = {"Origin": "http://testserver"}


async def ws_client(app, cookies=None) -> AsyncClient:
    c = AsyncClient(transport=ASGIWebSocketTransport(app=app), base_url="http://testserver")
    if cookies:
        c.cookies = cookies
    return c


async def close_code(c: AsyncClient, url: str, headers: dict) -> int | None:
    """Close code the server sends right after connecting (httpx-ws may wrap it in an ExceptionGroup)."""
    try:
        async with aconnect_ws(url, c, headers=headers) as ws:
            await asyncio.wait_for(ws.receive_text(), 5)
    except BaseException as exc:  # noqa: BLE001
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        if isinstance(exc, WebSocketDisconnect):
            return exc.code
        raise
    return None


async def recv_until(ws, kind: str, timeout: float = 10.0) -> list:
    """Collect frames (dicts, or bytes for audio) until a JSON frame of `kind` arrives."""
    frames = []
    while True:
        msg = await asyncio.wait_for(ws.receive(), timeout)
        data = msg.data
        if isinstance(data, bytes | bytearray):
            frames.append(bytes(data))
            continue
        obj = json.loads(data)
        frames.append(obj)
        if obj.get("type") == kind:
            return frames


async def test_voice_turn_streams_transcript_tokens_and_audio(app, make_user, owner_sql):
    u = await make_user()
    sid = (await u.post("/api/v1/chat/sessions", json={})).json()["id"]
    async with (
        await ws_client(app, u.http.cookies) as c,
        aconnect_ws(
            f"/api/v1/voice/ws?session_id={sid}", c, headers=ORIGIN, max_message_size_bytes=8 * 1024 * 1024
        ) as ws,
    ):
        ready = json.loads(await ws.receive_text())
        assert ready["type"] == "ready" and ready["session_id"] == sid
        await ws.send_bytes(b"MOCK:Hello there. Can you help me practise small talk for a conference?")
        frames = await recv_until(ws, "turn_done")
    dicts = [f for f in frames if isinstance(f, dict)]
    assert dicts[0] == {
        "type": "transcript",
        "text": "Hello there. Can you help me practise small talk for a conference?",
        "turn": 1,
    }
    assert any(d["type"] == "token" for d in dicts)
    audio_meta = [d for d in dicts if d["type"] == "audio"]
    blobs = [f for f in frames if isinstance(f, bytes)]
    assert audio_meta and len(blobs) == len(audio_meta)
    assert [m["seq"] for m in audio_meta] == sorted(m["seq"] for m in audio_meta)
    assert blobs[0][:4] == b"RIFF" and audio_meta[0]["mime"] == "audio/wav"
    done = dicts[-1]
    assert done["message_id"] and {"stt_ms", "first_token_ms", "first_audio_ms"} <= done["latency"].keys()
    rows = owner_sql(
        "SELECT role, modality FROM chat_messages WHERE session_id = %(s)s ORDER BY created_at", {"s": sid}
    )
    assert rows == [("user", "voice"), ("assistant", "voice")]
    vs = owner_sql(
        "SELECT utterances, ended_at IS NOT NULL, first_audio_ms_avg FROM voice_sessions WHERE chat_session_id = %(s)s",
        {"s": sid},
    )
    assert vs[0][0] == 1 and vs[0][1] and vs[0][2] is not None
    # replay a message as audio (re-synthesized, never stored)
    r = await u.get(f"/api/v1/chat/messages/{done['message_id']}/audio")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"


async def test_barge_in_cancels_turn_and_saves_partial(app, make_user, owner_sql, monkeypatch):
    monkeypatch.setenv("MOCK_LLM_DELAY_MS", "40")
    u = await make_user()
    sid = (await u.post("/api/v1/chat/sessions", json={})).json()["id"]
    async with (
        await ws_client(app, u.http.cookies) as c,
        aconnect_ws(
            f"/api/v1/voice/ws?session_id={sid}", c, headers=ORIGIN, max_message_size_bytes=8 * 1024 * 1024
        ) as ws,
    ):
        await ws.receive_text()
        await ws.send_bytes(b"MOCK:Tell me something about meetings in English please")
        await recv_until(ws, "token")
        await ws.send_text(json.dumps({"type": "barge_in"}))
        frames = await recv_until(ws, "interrupted")
        assert frames[-1]["turn"] == 1
        # a new utterance after barge-in works normally
        await ws.send_bytes(b"MOCK:Sorry, can we talk about job interviews instead?")
        frames = await recv_until(ws, "turn_done", timeout=20)
        assert frames[-1]["turn"] == 2
    rows = owner_sql(
        "SELECT role, interrupted FROM chat_messages WHERE session_id = %(s)s ORDER BY created_at", {"s": sid}
    )
    assert rows == [("user", False), ("assistant", True), ("user", False), ("assistant", False)]
    assert (
        owner_sql("SELECT barge_ins FROM voice_sessions WHERE chat_session_id = %(s)s", {"s": sid})[0][0] == 1
    )


async def test_ws_rejects_bad_origin_and_anonymous(app, make_user):
    u = await make_user()
    async with await ws_client(app, u.http.cookies) as c:
        assert await close_code(c, "/api/v1/voice/ws", {"Origin": "https://evil.example"}) == 4403
    async with await ws_client(app) as c:
        assert await close_code(c, "/api/v1/voice/ws", ORIGIN) == 4401


async def test_ws_rejects_foreign_session(app, make_user):
    a, b = await make_user(), await make_user()
    sid = (await a.post("/api/v1/chat/sessions", json={})).json()["id"]
    async with await ws_client(app, b.http.cookies) as c:
        assert await close_code(c, f"/api/v1/voice/ws?session_id={sid}", ORIGIN) == 4404
    # and B cannot replay A's messages as audio
    async with (
        await ws_client(app, a.http.cookies) as c,
        aconnect_ws(
            f"/api/v1/voice/ws?session_id={sid}", c, headers=ORIGIN, max_message_size_bytes=8 * 1024 * 1024
        ) as ws,
    ):
        await ws.receive_text()
        await ws.send_bytes(b"MOCK:Hi there, how are you today?")
        done = (await recv_until(ws, "turn_done"))[-1]
    assert (await b.get(f"/api/v1/chat/messages/{done['message_id']}/audio")).status_code == 404


def test_split_sentences():
    out, tail = split_sentences("Hi. Great to meet you today. How was your trip? I hope")
    assert out == ["Hi. Great to meet you today.", "How was your trip?"]
    assert tail == "I hope"
    assert split_sentences("No boundary yet") == ([], "No boundary yet")
