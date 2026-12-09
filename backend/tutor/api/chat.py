import asyncio
import json
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from tutor.api.deps import CurrentUser, current_user, verify_csrf
from tutor.ratelimit import limiter
from tutor.services import chat, learning

router = APIRouter(tags=["chat"], dependencies=[Depends(verify_csrf)])
HEARTBEAT_S = 15


class SessionIn(BaseModel):
    language: str = "en"
    title: str | None = Field(default=None, max_length=120)


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class RatingIn(BaseModel):
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=1000)


class AnswerIn(BaseModel):
    answer: str | int


@router.post("/chat/sessions", status_code=201)
async def create_session(body: SessionIn, user: CurrentUser = Depends(current_user)) -> dict:
    return await chat.create_session(user.id, body.language, body.title)


@router.get("/chat/sessions")
async def list_sessions(user: CurrentUser = Depends(current_user)) -> list[dict]:
    return await chat.list_sessions(user.id)


@router.get("/chat/sessions/{session_id}")
async def get_session(session_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await chat.get_session(user.id, session_id)


@router.delete("/chat/sessions/{session_id}", status_code=204)
async def delete_session(session_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> Response:
    await chat.delete_session(user.id, session_id)
    return Response(status_code=204)


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat/sessions/{session_id}/messages")
async def send_message(
    session_id: uuid.UUID, body: MessageIn, request: Request, user: CurrentUser = Depends(current_user)
) -> StreamingResponse:
    """Send a message; the reply streams as text/event-stream (token, tool_start, tool_end, card, done)."""
    limiter.check(f"chat:{user.id}", limit=30, window_s=60)
    await chat.ensure_session(user.id, session_id)  # 404 before the stream starts
    queue: asyncio.Queue = asyncio.Queue()

    def emit(event: str, data: dict) -> None:
        queue.put_nowait((event, data))

    async def runner():
        try:
            await chat.run_turn(user.id, session_id, body.content, emit)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # report and close the stream
            code = getattr(exc, "code", "tutor_error")
            emit("error", {"code": code, "message": getattr(exc, "message", "The tutor could not answer")})
        finally:
            queue.put_nowait(None)

    task = asyncio.create_task(runner())

    async def stream():
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                if item is None:
                    break
                yield sse(*item)
        finally:
            if not task.done():  # client aborted (Stop button / disconnect)
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})  # fmt: skip


@router.post("/chat/messages/{message_id}/rating", status_code=204)
async def rate(message_id: uuid.UUID, body: RatingIn, user: CurrentUser = Depends(current_user)) -> Response:
    await chat.rate_message(user.id, message_id, body.rating, body.comment)
    return Response(status_code=204)


@router.get("/questions/{question_id}")
async def get_question(question_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await learning.get_question(user.id, question_id)


@router.post("/questions/{question_id}/answers")
async def answer_question(
    question_id: uuid.UUID, body: AnswerIn, user: CurrentUser = Depends(current_user)
) -> dict:
    out = await learning.answer_question(user.id, question_id, str(body.answer))
    q = out["question"]
    if out["session_id"]:
        verdict = "correct" if q["result"]["correct"] else "not correct"
        await chat.add_event_message(
            user.id,
            out["session_id"],
            f"Bạn trả lời {'đúng' if q['result']['correct'] else 'chưa đúng'}: {q['prompt']}",
            f"The learner answered the question “{q['prompt']}”: {verdict}. Feedback given: {q['result']['feedback']}",
        )
    return q


@router.get("/conversations/{conv_id}")
async def get_conversation(conv_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await learning.get_conversation(user.id, conv_id)


@router.post("/conversations/{conv_id}/finish")
async def finish_conversation(conv_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await learning.finish_conversation(user.id, conv_id)
