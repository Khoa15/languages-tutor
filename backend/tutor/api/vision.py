"""Per-user Vision LLM setting: which model reads images in the learner's documents."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from tutor.api.deps import CurrentUser, current_user, verify_csrf
from tutor.ratelimit import limiter
from tutor.services import vision as svc

router = APIRouter(tags=["vision"], dependencies=[Depends(verify_csrf)])


class VisionSettingsIn(BaseModel):
    enabled: bool = True
    provider: Literal["local", "openrouter", "openai", "nim"] = "local"
    model: str | None = Field(default=None, max_length=120)
    local_endpoint: str | None = Field(default=None, max_length=300)
    # None: keep the saved key; "": remove it. Never returned by the API.
    api_key: str | None = Field(default=None, max_length=400)
    cloud_consent: bool = False


@router.get("/me/vision-settings")
async def get_vision(user: CurrentUser = Depends(current_user)) -> dict:
    return await svc.get_settings_for(user.id)


@router.put("/me/vision-settings")
async def put_vision(body: VisionSettingsIn, user: CurrentUser = Depends(current_user)) -> dict:
    limiter.check(f"vision_put:{user.id}", 30, 3600)
    return await svc.save_settings(user.id, body.model_dump())


@router.get("/me/vision-settings/local-models")
async def local_models(endpoint: str | None = None, user: CurrentUser = Depends(current_user)) -> dict:
    limiter.check(f"vision_models:{user.id}", 30, 600)
    return await svc.local_models(user.id, endpoint)


@router.post("/me/vision-settings/test")
async def test_vision(user: CurrentUser = Depends(current_user)) -> dict:
    limiter.check(f"vision_test:{user.id}", 10, 3600)
    return await svc.check_settings(user.id)
