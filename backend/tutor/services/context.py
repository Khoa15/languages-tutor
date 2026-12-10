"""Learning context for the Tutor: profile, goals, the roadmap's next step (or a CEFR fallback)."""

import uuid
from typing import Any

from sqlalchemy import text

from lt_shared.cefr import describe_level, framework
from tutor.db import user_session


async def load_profile(user_id: uuid.UUID | str, language: str = "en") -> dict[str, Any]:
    async with user_session(user_id) as s:
        p = (await s.execute(text("SELECT * FROM user_profiles"))).first()
        lang = (
            await s.execute(text("SELECT * FROM user_languages WHERE language_code = :l"), {"l": language})
        ).first()
        goals = (
            await s.execute(
                text(
                    "SELECT title, description, target_level, deadline FROM learning_goals WHERE status = 'active' ORDER BY created_at"
                )
            )
        ).all()
    return {
        "level": lang.level if lang else "B1",
        "self_level": lang.self_level if lang else None,
        "test_level": lang.test_level if lang else None,
        "native_language": p.native_language if p else "vi",
        "interests": list(p.interests) if p else [],
        "sessions_per_week": p.sessions_per_week if p else 3,
        "minutes_per_session": p.minutes_per_session if p else 30,
        "goals": [
            {
                "title": g.title,
                "description": g.description,
                "target_level": g.target_level,
                "deadline": g.deadline.isoformat() if g.deadline else None,
            }
            for g in goals
        ],
    }


def fallback_next_step(level: str, language: str = "en") -> dict[str, Any]:
    """Used when there is no roadmap yet (or Planner is down and no snapshot exists)."""
    lv = framework(language)["levels"][level]
    return {
        "id": None,
        "skill": "speaking",
        "topic": lv["vocabulary"][0],
        "level": level,
        "activity": "lesson",
        "objectives": [lv["functions"][0], lv["grammar"][0]],
        "cefr_description": describe_level(level, language),
        "source": "cefr_fallback",
    }


async def load_roadmap_context(user_id: uuid.UUID | str, level: str, language: str = "en") -> dict[str, Any]:
    """Roadmap snapshot synced from the Planner; CEFR fallback when there is none yet."""
    async with user_session(user_id) as s:
        snap = (
            await s.execute(text("SELECT * FROM roadmap_snapshots WHERE language_code = :l"), {"l": language})
        ).first()
    if snap is None or snap.roadmap is None or snap.next_step is None:
        status = snap.status if snap else "none"
        return {
            "version": None,
            "milestone": None,
            "status": status,
            "next_step": fallback_next_step(level, language),
        }
    milestone = next(
        (
            m["title"]
            for m in snap.roadmap["milestones"]
            if any(st["id"] == snap.next_step["id"] for st in m["steps"])
        ),
        None,
    )
    return {"version": snap.version, "milestone": milestone, "status": snap.status,
            "next_step": snap.next_step | {"source": "roadmap"}}  # fmt: skip


async def document_metadata(user_id: uuid.UUID | str) -> list[dict[str, Any]]:
    """Metadata of ready documents for the Planner (title, topics, level, required); never content."""
    from tutor.services import documents

    return await documents.document_metadata(user_id)


async def load_knowledge(user_id: uuid.UUID | str) -> list[dict[str, Any]]:
    """Knowledge context entries the user enabled (style, role, rules)."""
    from tutor.services import documents

    return await documents.list_knowledge(user_id, only_enabled=True)


async def load_context(user_id: uuid.UUID | str, language: str = "en") -> dict[str, Any]:
    profile = await load_profile(user_id, language)
    roadmap = await load_roadmap_context(user_id, profile["level"], language)
    knowledge = await load_knowledge(user_id)
    return {"profile": profile, "roadmap": roadmap, "knowledge": knowledge}
