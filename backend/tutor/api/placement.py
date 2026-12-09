import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from tutor.api.deps import CurrentUser, current_user, verify_csrf
from tutor.api.me import Level
from tutor.services import placement

router = APIRouter(prefix="/me/placement-tests", tags=["placement"], dependencies=[Depends(verify_csrf)])


class StartIn(BaseModel):
    language: str = "en"
    self_level: Level


class AnswerIn(BaseModel):
    index: int = Field(ge=0, le=10)
    answer: int | str


@router.post("", status_code=201)
async def start_test(body: StartIn, user: CurrentUser = Depends(current_user)) -> dict:
    return await placement.start(user.id, body.language, body.self_level)


@router.get("/{test_id}")
async def get_test(test_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await placement.get(user.id, test_id)


@router.post("/{test_id}/answers")
async def answer(test_id: uuid.UUID, body: AnswerIn, user: CurrentUser = Depends(current_user)) -> dict:
    return await placement.answer(user.id, test_id, body.index, body.answer)
