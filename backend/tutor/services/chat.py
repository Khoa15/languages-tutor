"""Chat sessions and the turn runner that drives the Tutor graph and persists the result."""

import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from sqlalchemy import text

from lt_shared.gateway import parse_spec
from tutor.agent import runtime
from tutor.config import get_settings
from tutor.db import user_session
from tutor.errors import ApiError, not_found
from tutor.services.models import provider_keys
from tutor.services.usage import record_usage

logger = logging.getLogger(__name__)
Emit = Callable[[str, dict[str, Any]], None]
TOOL_LABELS = {
    "documentLanguages": "Đang tìm trong tài liệu của bạn…",
    "profileUsers": "Đang xem hồ sơ của bạn…",
    "getRoadmap": "Đang xem lộ trình…",
    "createConversation": "Đang tạo bài nhập vai…",
    "createShortQuestion": "Đang tạo câu hỏi…",
    "createIeltsTask1": "Đang vẽ biểu đồ IELTS Task 1…",
    "assessIeltsTask1": "Đang chấm bài Task 1…",
    "sendFeedback": "Đang gửi góp ý tới Planner…",
}

# One running turn per chat session (tutor-api is a single process).
_active: dict[str, asyncio.Task] = {}


def session_out(r) -> dict:
    return {"id": str(r.id), "title": r.title or "Buổi học mới", "language": r.language_code,
            "created_at": r.created_at.isoformat(),
            "last_message_at": r.last_message_at.isoformat() if r.last_message_at else None}  # fmt: skip


def message_out(r, rating: int | None = None) -> dict:
    return {"id": str(r.id), "role": r.role, "content": r.content, "modality": r.modality,
            "interrupted": r.interrupted, "cards": r.cards, "tools": r.tools, "rating": rating,
            "created_at": r.created_at.isoformat()}  # fmt: skip


async def create_session(user_id: uuid.UUID, language: str = "en", title: str | None = None) -> dict:
    async with user_session(user_id) as s:
        r = (
            await s.execute(
                text(
                    "INSERT INTO chat_sessions (user_id, language_code, title) VALUES (:u, :l, :t) RETURNING *"
                ),
                {"u": user_id, "l": language, "t": title},
            )
        ).one()
    return session_out(r)


async def list_sessions(user_id: uuid.UUID) -> list[dict]:
    async with user_session(user_id) as s:
        rows = (
            await s.execute(
                text(
                    "SELECT * FROM chat_sessions ORDER BY coalesce(last_message_at, created_at) DESC LIMIT 100"
                )
            )
        ).all()
    return [session_out(r) for r in rows]


async def get_session(user_id: uuid.UUID, session_id: uuid.UUID) -> dict:
    async with user_session(user_id) as s:
        r = (await s.execute(text("SELECT * FROM chat_sessions WHERE id = :id"), {"id": session_id})).first()
        if r is None:
            raise not_found("session")
        msgs = (
            await s.execute(
                text(
                    "SELECT m.*, r.rating FROM chat_messages m LEFT JOIN message_ratings r ON r.message_id = m.id "
                    "WHERE m.session_id = :id ORDER BY m.created_at"
                ),
                {"id": session_id},
            )
        ).all()
    return session_out(r) | {"messages": [message_out(m, m.rating) for m in msgs]}


async def delete_session(user_id: uuid.UUID, session_id: uuid.UUID) -> None:
    async with user_session(user_id) as s:
        res = await s.execute(text("DELETE FROM chat_sessions WHERE id = :id"), {"id": session_id})
        if res.rowcount == 0:
            raise not_found("session")
    await runtime.saver().adelete_thread(str(session_id))


async def rate_message(user_id: uuid.UUID, message_id: uuid.UUID, rating: int, comment: str | None) -> None:
    async with user_session(user_id) as s:
        m = (
            await s.execute(
                text("SELECT id FROM chat_messages WHERE id = :id AND role = 'assistant'"), {"id": message_id}
            )
        ).first()
        if m is None:
            raise not_found("message")
        await s.execute(
            text(
                "INSERT INTO message_ratings (user_id, message_id, rating, comment) VALUES (:u, :m, :r, :c) "
                "ON CONFLICT (message_id) DO UPDATE SET rating = :r, comment = :c"
            ),
            {"u": user_id, "m": message_id, "r": rating, "c": comment},
        )


async def add_event_message(user_id: uuid.UUID, session_id: str, content: str, note_for_tutor: str) -> None:
    """Show an event in the transcript and let the Tutor know about it in its thread state."""
    async with user_session(user_id) as s:
        await s.execute(
            text(
                "INSERT INTO chat_messages (user_id, session_id, role, content) VALUES (:u, :s, 'event', :c)"
            ),
            {"u": user_id, "s": session_id, "c": content},
        )
    try:
        await runtime.graph().aupdate_state(
            {"configurable": {"thread_id": session_id}},
            {"messages": [HumanMessage(f"[app event] {note_for_tutor}")]},
            as_node="agent",
        )
    except Exception:
        logger.warning("event_state_update_failed", exc_info=True)


async def ensure_session(user_id: uuid.UUID, session_id: uuid.UUID) -> Any:
    async with user_session(user_id) as s:
        r = (await s.execute(text("SELECT * FROM chat_sessions WHERE id = :id"), {"id": session_id})).first()
    if r is None:
        raise not_found("session")
    return r


async def run_turn(user_id: uuid.UUID, session_id: uuid.UUID, user_text: str, emit: Emit,
                   modality: str = "text") -> dict | None:  # fmt: skip
    """Run one Tutor turn: stream events through `emit`, persist the user and assistant messages.

    If the task is cancelled (user pressed Stop, barge-in, disconnect) the partial answer is saved
    with interrupted=true."""
    sid = str(session_id)
    if sid in _active and not _active[sid].done():
        raise ApiError(409, "turn_in_progress", "The tutor is still answering in this session")
    _active[sid] = asyncio.current_task()  # type: ignore[assignment]

    session = await ensure_session(user_id, session_id)
    async with user_session(user_id) as s:
        await s.execute(
            text(
                "INSERT INTO chat_messages (user_id, session_id, role, content, modality) VALUES (:u, :s, 'user', :c, :m)"
            ),
            {"u": user_id, "s": session_id, "c": user_text, "m": modality},
        )
        await s.execute(
            text(
                "UPDATE chat_sessions SET last_message_at = now(), title = coalesce(title, :t) WHERE id = :s"
            ),
            {"s": session_id, "t": user_text[:60]},
        )

    parts: list[str] = []
    cards: list[dict] = []
    tools_used: list[str] = []
    usage = {"input_tokens": 0, "output_tokens": 0}
    interrupted = False
    config = {"configurable": {"thread_id": sid}, "recursion_limit": 40}
    inputs = {"messages": [HumanMessage(user_text)], "user_id": str(user_id), "session_id": sid,
              "language": session.language_code, "mode": modality}  # fmt: skip
    try:
        async for mode, chunk in runtime.graph().astream(
            inputs, config, stream_mode=["messages", "custom", "updates"]
        ):
            if mode == "messages":
                msg, meta = chunk
                if meta.get("langgraph_node") in ("agent", "final_answer") and isinstance(
                    msg, AIMessageChunk | AIMessage
                ):
                    if msg.content:
                        piece = msg.content if isinstance(msg.content, str) else "".join(
                            c.get("text", "") for c in msg.content if isinstance(c, dict))  # fmt: skip
                        if piece:
                            parts.append(piece)
                            emit("token", {"text": piece})
                    um = getattr(msg, "usage_metadata", None)
                    if um:
                        usage["input_tokens"] += um.get("input_tokens", 0)
                        usage["output_tokens"] += um.get("output_tokens", 0)
            elif mode == "custom" and isinstance(chunk, dict) and chunk.get("type") == "card":
                cards.append(chunk["card"])
                emit("card", chunk["card"])
            elif mode == "updates":
                for node, update in chunk.items():
                    if node == "agent" and update:
                        for m in update.get("messages", []):
                            for tc in getattr(m, "tool_calls", None) or []:
                                tools_used.append(tc["name"])
                                emit(
                                    "tool_start",
                                    {"name": tc["name"], "label": TOOL_LABELS.get(tc["name"], "")},
                                )
                    elif node == "tools" and update:
                        for m in update.get("messages", []):
                            emit(
                                "tool_end",
                                {"name": getattr(m, "name", ""), "ok": getattr(m, "status", "") != "error"},
                            )
    except asyncio.CancelledError:
        interrupted = True
        raise
    finally:
        content = "".join(parts)
        saved = await asyncio.shield(
            _persist(user_id, session_id, content, cards, tools_used, modality, interrupted, usage)
        )
        if interrupted and content:
            try:
                await asyncio.shield(
                    runtime.graph().aupdate_state(
                        config, {"messages": [AIMessage(content + " [interrupted]")]}, as_node="agent"
                    )  # fmt: skip
                )
            except Exception:
                logger.warning("interrupted_state_update_failed", exc_info=True)
        _active.pop(sid, None)
    if saved and not interrupted:
        from tutor.services import quality

        try:
            await quality.maybe_enqueue_answer_eval(user_id, saved["id"], tools_used)
        except Exception:
            logger.warning("answer_eval_enqueue_failed", exc_info=True)
    emit("done", {"message_id": saved["id"] if saved else None})
    return saved


async def _persist(
    user_id, session_id, content, cards, tools_used, modality, interrupted, usage
) -> dict | None:
    s_ = get_settings()
    spec = parse_spec(s_.llm_tutor, provider_keys())
    await record_usage(
        user_id, "chat", spec.provider, spec.model, usage["input_tokens"], usage["output_tokens"]
    )
    if not content and not cards:
        return None
    async with user_session(user_id) as s:
        r = (
            await s.execute(
                text(
                    "INSERT INTO chat_messages (user_id, session_id, role, content, modality, interrupted, cards, tools) "
                    "VALUES (:u, :s, 'assistant', :c, :m, :i, CAST(:cards AS jsonb), CAST(:tools AS jsonb)) RETURNING *"
                ),
                {
                    "u": user_id,
                    "s": session_id,
                    "c": content,
                    "m": modality,
                    "i": interrupted,
                    "cards": json.dumps(cards),
                    "tools": json.dumps(tools_used),
                },  # fmt: skip
            )
        ).one()
        await s.execute(
            text("UPDATE chat_sessions SET last_message_at = now() WHERE id = :s"), {"s": session_id}
        )
    return message_out(r)
