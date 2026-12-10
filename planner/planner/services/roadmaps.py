"""Roadmap storage. Versions are never overwritten: each change creates a new roadmap_versions row."""

import json
import uuid
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lt_shared.cefr import describe_level
from lt_shared.internal_api import Milestone, RoadmapOut, Step, VersionSummary
from planner.db import system_session


class StaleBaseVersion(Exception):
    pass


async def upsert_learner(user_id: uuid.UUID, language: str, snapshot: dict) -> None:
    async with system_session() as s:
        await s.execute(
            text(
                "INSERT INTO learners (user_id, language, snapshot) VALUES (:u, :l, CAST(:s AS jsonb)) "
                "ON CONFLICT (user_id, language) DO UPDATE SET snapshot = EXCLUDED.snapshot, updated_at = now()"
            ),
            {"u": user_id, "l": language, "s": json.dumps(snapshot, default=str)},
        )


async def get_learner(user_id: uuid.UUID | str, language: str) -> dict | None:
    async with system_session() as s:
        r = (await s.execute(text("SELECT snapshot FROM learners WHERE user_id = :u AND language = :l"),
                             {"u": user_id, "l": language})).first()  # fmt: skip
    return r.snapshot if r else None


async def _version_row(s: AsyncSession, user_id, language: str, version: int | None):
    rm = (await s.execute(text("SELECT * FROM roadmaps WHERE user_id = :u AND language = :l"),
                          {"u": user_id, "l": language})).first()  # fmt: skip
    if rm is None or rm.active_version is None:
        return None, None
    v = version or rm.active_version
    vr = (await s.execute(text("SELECT * FROM roadmap_versions WHERE roadmap_id = :r AND version = :v"),
                          {"r": rm.id, "v": v})).first()  # fmt: skip
    return rm, vr


async def get_roadmap(user_id, language: str, version: int | None = None) -> RoadmapOut | None:
    async with system_session() as s:
        rm, vr = await _version_row(s, user_id, language, version)
        if vr is None:
            return None
        ms = (
            await s.execute(text("SELECT * FROM milestones WHERE version_id = :v ORDER BY idx"), {"v": vr.id})
        ).all()
        steps = (
            await s.execute(
                text("SELECT * FROM roadmap_steps WHERE version_id = :v ORDER BY idx"), {"v": vr.id}
            )
        ).all()
    by_m: dict[Any, list] = {}
    for st in steps:
        by_m.setdefault(st.milestone_id, []).append(
            Step(
                id=str(st.id),
                index=st.idx,
                skill=st.skill,
                topic=st.topic,
                level=st.level,
                activity=st.activity,
                scenario=st.scenario,
                objectives=st.objectives,
                status=st.status,
            )  # fmt: skip
        )
    milestones = [
        Milestone(
            id=str(m.id),
            index=m.idx,
            title=m.title,
            target_level=m.target_level,
            due_date=m.due_date,
            criteria=m.criteria,
            steps=by_m.get(m.id, []),
        )  # fmt: skip
        for m in ms
    ]
    return RoadmapOut(roadmap_id=str(rm.id), language=language, version=vr.version, trigger=vr.trigger,
                      reason=vr.reason, rationale=vr.rationale, created_at=vr.created_at, milestones=milestones)  # fmt: skip


def next_step(roadmap: RoadmapOut) -> Step | None:
    for m in roadmap.milestones:
        for st in m.steps:
            if st.status != "done":
                return st.model_copy(update={"cefr_description": describe_level(st.level, roadmap.language)})
    return None


async def list_versions(user_id, language: str) -> list[VersionSummary]:
    async with system_session() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT v.* FROM roadmap_versions v JOIN roadmaps r ON r.id = v.roadmap_id "
                    "WHERE r.user_id = :u AND r.language = :l ORDER BY v.version DESC"
                ),
                {"u": user_id, "l": language},
            )
        ).all()
    return [VersionSummary(version=r.version, trigger=r.trigger, reason=r.reason, rationale=r.rationale,
                           created_at=r.created_at) for r in rows]  # fmt: skip


async def save_roadmap(
    user_id: uuid.UUID, language: str, trigger: str, reason: str, rationale: str, milestones: list[dict],
    base_version: int | None,
) -> int:  # fmt: skip
    """Create a new version. Optimistic lock: rejected if base_version is no longer the active one."""
    async with system_session() as s:
        await s.execute(
            text(
                "INSERT INTO roadmaps (user_id, language) VALUES (:u, :l) ON CONFLICT (user_id, language) DO NOTHING"
            ),
            {"u": user_id, "l": language},
        )
        rm = (await s.execute(text("SELECT * FROM roadmaps WHERE user_id = :u AND language = :l FOR UPDATE"),
                              {"u": user_id, "l": language})).one()  # fmt: skip
        if rm.active_version != base_version:
            raise StaleBaseVersion(f"active={rm.active_version} base={base_version}")
        version = (rm.active_version or 0) + 1
        vid = (
            await s.execute(
                text(
                    "INSERT INTO roadmap_versions (roadmap_id, user_id, version, base_version, trigger, reason, rationale) "
                    "VALUES (:r, :u, :v, :b, :t, :re, :ra) RETURNING id"
                ),
                {
                    "r": rm.id,
                    "u": user_id,
                    "v": version,
                    "b": base_version,
                    "t": trigger,
                    "re": reason,
                    "ra": rationale,
                },
            )
        ).scalar_one()
        step_idx = 0
        for mi, m in enumerate(milestones):
            mid = (
                await s.execute(
                    text(
                        "INSERT INTO milestones (version_id, user_id, idx, title, target_level, due_date, criteria) "
                        "VALUES (:v, :u, :i, :t, :tl, :d, :c) RETURNING id"
                    ),
                    {
                        "v": vid,
                        "u": user_id,
                        "i": mi,
                        "t": m["title"],
                        "tl": m["target_level"],
                        "d": _as_date(m.get("due_date")),
                        "c": m.get("criteria"),
                    },  # fmt: skip
                )
            ).scalar_one()
            for st in m["steps"]:
                await s.execute(
                    text(
                        "INSERT INTO roadmap_steps (milestone_id, version_id, user_id, idx, skill, topic, level, "
                        "activity, scenario, objectives, status, carried_from) VALUES (:m, :v, :u, :i, :sk, :t, :l, "
                        ":a, :sc, CAST(:o AS jsonb), :st, :cf)"
                    ),
                    {
                        "m": mid,
                        "v": vid,
                        "u": user_id,
                        "i": step_idx,
                        "sk": st["skill"],
                        "t": st["topic"],
                        "l": st["level"],
                        "a": st["activity"],
                        "sc": st.get("scenario"),
                        "o": json.dumps(st.get("objectives", [])),
                        "st": st.get("status", "todo"),
                        "cf": st.get("carried_from"),
                    },  # fmt: skip
                )
                step_idx += 1
        await s.execute(text("UPDATE roadmaps SET active_version = :v, updated_at = now() WHERE id = :r"),
                        {"v": version, "r": rm.id})  # fmt: skip
    return version


def _as_date(v) -> date | None:
    if v is None or isinstance(v, date):
        return v
    return date.fromisoformat(str(v))


async def record_progress(user_id: uuid.UUID, events: list[dict]) -> int:
    """Store events (dedup by event_id) and advance step status. Returns how many were new."""
    new = 0
    async with system_session() as s:
        for e in events:
            res = await s.execute(
                text(
                    "INSERT INTO progress_events (event_id, user_id, language, type, step_id, data, occurred_at) "
                    "VALUES (:id, :u, :l, :t, :st, CAST(:d AS jsonb), :o) ON CONFLICT (event_id) DO NOTHING"
                ),
                {
                    "id": e["event_id"],
                    "u": user_id,
                    "l": e.get("language", "en"),
                    "t": e["type"],
                    "st": e.get("step_id"),
                    "d": json.dumps(e.get("data", {})),
                    "o": e["occurred_at"],
                },  # fmt: skip
            )
            if res.rowcount == 0 or not e.get("step_id"):
                new += res.rowcount
                continue
            new += 1
            step = (await s.execute(text("SELECT * FROM roadmap_steps WHERE id = :id AND user_id = :u"),
                                    {"id": e["step_id"], "u": user_id})).first()  # fmt: skip
            if step is None:
                continue
            n = (await s.execute(text("SELECT count(*) FROM progress_events WHERE step_id = :id"),
                                 {"id": step.id})).scalar_one()  # fmt: skip
            # A step is done when its own activity happened, or after 3 learning events on it.
            done = (
                e["type"] == "step_completed"
                or (step.activity == "quiz" and e["type"] == "question_answered" and n >= 2)
                or (step.activity == "conversation" and e["type"] == "conversation_finished")
                or n >= 3
            )
            await s.execute(text("UPDATE roadmap_steps SET status = :st WHERE id = :id"),
                            {"st": "done" if done else "in_progress", "id": step.id})  # fmt: skip
    return new


async def learning_history(user_id, language: str) -> dict:
    async with system_session() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT coalesce(data->>'skill', type) AS skill, count(*) AS n, "
                    "avg(CASE WHEN (data->>'correct')::boolean THEN 1.0 WHEN data ? 'correct' THEN 0.0 END) AS accuracy "
                    "FROM progress_events WHERE user_id = :u AND language = :l GROUP BY 1"
                ),
                {"u": user_id, "l": language},
            )
        ).all()
    return {
        r.skill: {"events": r.n, "accuracy": float(r.accuracy) if r.accuracy is not None else None}
        for r in rows
    }


async def delete_learner(user_id: uuid.UUID) -> None:
    async with system_session() as s:
        for t in ("roadmaps", "learners", "progress_events", "feedback", "planner_jobs", "webhook_outbox"):
            await s.execute(text(f"DELETE FROM {t} WHERE user_id = :u"), {"u": user_id})
