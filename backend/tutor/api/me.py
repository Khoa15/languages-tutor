import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from tutor.api.auth import clear_auth_cookies
from tutor.api.deps import CurrentUser, current_user, verify_csrf
from tutor.db import user_session
from tutor.errors import ApiError, not_found
from tutor.services import account

Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
router = APIRouter(tags=["me"], dependencies=[Depends(verify_csrf)])


# --- who am I -----------------------------------------------------------------


@router.get("/me")
async def me(user: CurrentUser = Depends(current_user)) -> dict:
    async with user_session(user.id) as s:
        row = (
            await s.execute(
                text(
                    "SELECT u.id, u.email, u.ai_consent_at, p.display_name, p.onboarding_completed_at "
                    "FROM users u LEFT JOIN user_profiles p ON p.user_id = u.id WHERE u.id = :id"
                ),
                {"id": user.id},
            )
        ).first()
        if row is None:
            raise ApiError(401, "unauthorized", "Not authenticated")
        langs = (
            await s.execute(text("SELECT language_code, level FROM user_languages ORDER BY language_code"))
        ).all()
    return {
        "id": str(row.id),
        "email": row.email,
        "display_name": row.display_name,
        "ai_consent": row.ai_consent_at is not None,
        "onboarding_completed": row.onboarding_completed_at is not None,
        "languages": [{"code": r.language_code, "level": r.level} for r in langs],
    }


# --- profile ------------------------------------------------------------------


class ProfilePatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    native_language: str | None = Field(default=None, max_length=20)
    interests: list[str] | None = Field(default=None, max_length=20)
    sessions_per_week: int | None = Field(default=None, ge=1, le=14)
    minutes_per_session: int | None = Field(default=None, ge=5, le=240)


async def _profile(s, user_id: uuid.UUID) -> dict:
    p = (await s.execute(text("SELECT * FROM user_profiles WHERE user_id = :id"), {"id": user_id})).first()
    if p is None:
        raise not_found("profile")
    langs = (await s.execute(text("SELECT * FROM user_languages ORDER BY language_code"))).all()
    last_test = (
        await s.execute(
            text(
                "SELECT completed_at FROM placement_tests WHERE status = 'completed' ORDER BY completed_at DESC LIMIT 1"
            )
        )
    ).first()
    return {
        "display_name": p.display_name,
        "native_language": p.native_language,
        "interests": list(p.interests),
        "sessions_per_week": p.sessions_per_week,
        "minutes_per_session": p.minutes_per_session,
        "onboarding_completed": p.onboarding_completed_at is not None,
        "languages": [
            {
                "code": r.language_code,
                "self_level": r.self_level,
                "test_level": r.test_level,
                "level": r.level,
            }
            for r in langs
        ],
        "last_placement_test_at": last_test.completed_at.isoformat() if last_test else None,
    }


@router.get("/me/profile")
async def get_profile(user: CurrentUser = Depends(current_user)) -> dict:
    async with user_session(user.id) as s:
        return await _profile(s, user.id)


@router.patch("/me/profile")
async def patch_profile(body: ProfilePatch, user: CurrentUser = Depends(current_user)) -> dict:
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "interests" in changes:
        changes["interests"] = [i.strip()[:40] for i in changes["interests"] if i.strip()]
    async with user_session(user.id) as s:
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            await s.execute(
                text(f"UPDATE user_profiles SET {sets} WHERE user_id = :uid"), changes | {"uid": user.id}
            )
            await account.profile_changed(s, user.id)
        return await _profile(s, user.id)


# --- languages and level ------------------------------------------------------


class LanguageIn(BaseModel):
    self_level: Level


@router.put("/me/languages/{code}")
async def put_language(code: str, body: LanguageIn, user: CurrentUser = Depends(current_user)) -> dict:
    """Self-declared level. Without a placement test, the level in use is the self-declared one."""
    async with user_session(user.id) as s:
        lang = (
            await s.execute(text("SELECT code FROM languages WHERE code = :c AND enabled"), {"c": code})
        ).first()
        if lang is None:
            raise not_found("language")
        row = (
            await s.execute(
                text(
                    "INSERT INTO user_languages (user_id, language_code, self_level, level) VALUES (:u, :c, :l, :l) "
                    "ON CONFLICT (user_id, language_code) DO UPDATE SET self_level = EXCLUDED.self_level, "
                    "level = CASE WHEN user_languages.test_level IS NULL THEN EXCLUDED.self_level "
                    "ELSE user_languages.level END RETURNING *"
                ),
                {"u": user.id, "c": code, "l": body.self_level},
            )
        ).one()
        await account.profile_changed(s, user.id)
    return {
        "code": row.language_code,
        "self_level": row.self_level,
        "test_level": row.test_level,
        "level": row.level,
    }


@router.delete("/me/languages/{code}", status_code=204)
async def delete_language(code: str, user: CurrentUser = Depends(current_user)) -> Response:
    async with user_session(user.id) as s:
        res = await s.execute(text("DELETE FROM user_languages WHERE language_code = :c"), {"c": code})
        if res.rowcount == 0:
            raise not_found("language")
    return Response(status_code=204)


# --- goals --------------------------------------------------------------------


class GoalIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_level: Level | None = None
    deadline: date | None = None
    language_code: str = "en"


class GoalPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_level: Level | None = None
    deadline: date | None = None
    status: Literal["active", "achieved", "dropped"] | None = None


def _goal(r) -> dict:
    return {
        "id": str(r.id), "title": r.title, "description": r.description, "target_level": r.target_level,
        "deadline": r.deadline.isoformat() if r.deadline else None, "status": r.status,
        "language_code": r.language_code,
    }  # fmt: skip


@router.get("/me/goals")
async def list_goals(user: CurrentUser = Depends(current_user)) -> list[dict]:
    async with user_session(user.id) as s:
        rows = (await s.execute(text("SELECT * FROM learning_goals ORDER BY created_at"))).all()
    return [_goal(r) for r in rows]


@router.post("/me/goals", status_code=201)
async def create_goal(body: GoalIn, user: CurrentUser = Depends(current_user)) -> dict:
    async with user_session(user.id) as s:
        row = (
            await s.execute(
                text(
                    "INSERT INTO learning_goals (user_id, language_code, title, description, target_level, deadline) "
                    "VALUES (:u, :lc, :t, :d, :tl, :dl) RETURNING *"
                ),
                {
                    "u": user.id,
                    "lc": body.language_code,
                    "t": body.title,
                    "d": body.description,
                    "tl": body.target_level,
                    "dl": body.deadline,
                },  # fmt: skip
            )
        ).one()
        await account.profile_changed(s, user.id)
    return _goal(row)


@router.patch("/me/goals/{goal_id}")
async def patch_goal(goal_id: uuid.UUID, body: GoalPatch, user: CurrentUser = Depends(current_user)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    async with user_session(user.id) as s:
        if changes:
            sets = ", ".join(f"{k} = :{k}" for k in changes)
            row = (
                await s.execute(
                    text(f"UPDATE learning_goals SET {sets} WHERE id = :gid RETURNING *"),
                    changes | {"gid": goal_id},
                )
            ).first()
        else:
            row = (
                await s.execute(text("SELECT * FROM learning_goals WHERE id = :gid"), {"gid": goal_id})
            ).first()
        if row is None:
            raise not_found("goal")
        await account.profile_changed(s, user.id)
    return _goal(row)


@router.delete("/me/goals/{goal_id}", status_code=204)
async def delete_goal(goal_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> Response:
    async with user_session(user.id) as s:
        res = await s.execute(text("DELETE FROM learning_goals WHERE id = :gid"), {"gid": goal_id})
        if res.rowcount == 0:
            raise not_found("goal")
        await account.profile_changed(s, user.id)
    return Response(status_code=204)


# --- voice settings -----------------------------------------------------------


class VoiceSettingsIn(BaseModel):
    voice: Literal["alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer"] = "alloy"
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    autoplay: bool = True


@router.get("/me/voice-settings")
async def get_voice(user: CurrentUser = Depends(current_user)) -> dict:
    async with user_session(user.id) as s:
        r = (await s.execute(text("SELECT voice, speed, autoplay FROM voice_settings"))).first()
    return (
        {"voice": r.voice, "speed": r.speed, "autoplay": r.autoplay} if r else VoiceSettingsIn().model_dump()
    )


@router.put("/me/voice-settings")
async def put_voice(body: VoiceSettingsIn, user: CurrentUser = Depends(current_user)) -> dict:
    async with user_session(user.id) as s:
        await s.execute(
            text(
                "INSERT INTO voice_settings (user_id, voice, speed, autoplay) VALUES (:u, :v, :s, :a) "
                "ON CONFLICT (user_id) DO UPDATE SET voice = :v, speed = :s, autoplay = :a"
            ),
            {"u": user.id, "v": body.voice, "s": body.speed, "a": body.autoplay},
        )
    return body.model_dump()


# --- onboarding and account ---------------------------------------------------


@router.post("/me/onboarding/complete")
async def complete_onboarding(user: CurrentUser = Depends(current_user)) -> dict:
    async with user_session(user.id) as s:
        lang = (await s.execute(text("SELECT * FROM user_languages WHERE is_active LIMIT 1"))).first()
        if lang is None:
            raise ApiError(409, "level_required", "Choose your level (or take the test) first")
        await s.execute(
            text(
                "UPDATE user_profiles SET onboarding_completed_at = coalesce(onboarding_completed_at, now())"
            )
        )
        await account.onboarding_completed(s, user.id, lang.language_code)
        return await _profile(s, user.id)


@router.delete("/me", status_code=204)
async def delete_me(
    request: Request, response: Response, user: CurrentUser = Depends(current_user)
) -> Response:
    await account.delete_account(user.id)
    clear_auth_cookies(response)
    response.status_code = 204
    return response
