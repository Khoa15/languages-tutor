"""IELTS Writing Task 1 cards: read a chart task, submit an answer for assessment."""

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from tutor.api.deps import CurrentUser, current_user, verify_csrf
from tutor.ratelimit import limiter
from tutor.services import chat
from tutor.services.ielts import grading
from tutor.services.ielts import service as ielts

router = APIRouter(tags=["ielts"], dependencies=[Depends(verify_csrf)])


class EssayIn(BaseModel):
    essay: str = Field(min_length=1, max_length=6000)


@router.get("/ielts/task1/{task_id}")
async def get_task(task_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await ielts.get_task(user.id, task_id)


@router.post("/ielts/task1/{task_id}/submissions")
async def submit(task_id: uuid.UUID, body: EssayIn, user: CurrentUser = Depends(current_user)) -> dict:
    """Assess the answer on this task's exact chart; the result is also shown in the chat transcript."""
    limiter.check(f"ielts:{user.id}", limit=10, window_s=60)
    out = await ielts.assess(user.id, task_id, body.essay)
    r = out["result"]
    if out["session_id"]:
        await chat.add_event_message(
            user.id,
            out["session_id"],
            f"Bạn đã nộp bài IELTS Task 1 ({r['word_count']} từ): band ước lượng {r['overall']}",
            f"The learner submitted their IELTS Writing Task 1 answer for task {task_id} on the card. "
            f"Assessment: {grading.summary_for_tutor(r)}",
        )
    return out["card"]
