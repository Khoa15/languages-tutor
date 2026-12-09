"""Internal API, called only by tutor-api (service token). Prefix: /internal/v1."""

import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy import text

from lt_shared.internal_api import (
    CreateRoadmapRequest,
    FeedbackAccepted,
    FeedbackRequest,
    JobAccepted,
    JobStatus,
    LearnerSnapshot,
    ProgressBatch,
    RoadmapOut,
    Step,
    VersionSummary,
)
from planner import jobs
from planner.db import system_session
from planner.security import require_service_token
from planner.services import roadmaps

router = APIRouter(dependencies=[Depends(require_service_token)], tags=["internal"])


@router.put("/learners/{user_id}", status_code=204)
async def put_learner(user_id: uuid.UUID, body: LearnerSnapshot) -> Response:
    await roadmaps.upsert_learner(user_id, body.language, body.model_dump(mode="json"))
    return Response(status_code=204)


@router.delete("/learners/{user_id}", status_code=204)
async def delete_learner(user_id: uuid.UUID) -> Response:
    await roadmaps.delete_learner(user_id)
    return Response(status_code=204)


@router.post("/roadmaps", status_code=202)
async def create_roadmap(
    body: CreateRoadmapRequest, idempotency_key: str | None = Header(default=None)
) -> JobAccepted:
    if await roadmaps.get_learner(body.user_id, body.language) is None:
        raise HTTPException(409, "learner snapshot missing: PUT /learners first")
    job_id = await jobs.enqueue("roadmap_create", body.user_id, body.language, {}, idempotency_key)
    return JobAccepted(job_id=job_id)


@router.get("/learners/{user_id}/roadmaps/{language}")
async def get_roadmap(user_id: uuid.UUID, language: str, version: int | None = None) -> RoadmapOut:
    rm = await roadmaps.get_roadmap(user_id, language, version)
    if rm is None:
        raise HTTPException(404, "no roadmap")
    return rm


@router.get("/learners/{user_id}/roadmaps/{language}/next-step")
async def get_next_step(user_id: uuid.UUID, language: str) -> Step:
    rm = await roadmaps.get_roadmap(user_id, language)
    step = roadmaps.next_step(rm) if rm else None
    if step is None:
        raise HTTPException(404, "no next step")
    return step


@router.get("/learners/{user_id}/roadmaps/{language}/versions")
async def get_versions(user_id: uuid.UUID, language: str) -> list[VersionSummary]:
    return await roadmaps.list_versions(user_id, language)


@router.post("/learners/{user_id}/progress-events")
async def post_progress(user_id: uuid.UUID, body: ProgressBatch) -> dict:
    new = await roadmaps.record_progress(user_id, [e.model_dump(mode="json") for e in body.events])
    return {"accepted": len(body.events), "new": new}


@router.post("/learners/{user_id}/feedback", status_code=202)
async def post_feedback(user_id: uuid.UUID, body: FeedbackRequest,
                        idempotency_key: str | None = Header(default=None)) -> FeedbackAccepted:  # fmt: skip
    async with system_session() as s:
        row = (
            await s.execute(
                text(
                    "INSERT INTO feedback (external_id, user_id, language, category, message, step_id) "
                    "VALUES (:e, :u, :l, :c, :m, :st) ON CONFLICT (external_id) DO UPDATE SET updated_at = now() "
                    "RETURNING id"
                ),
                {
                    "e": body.feedback_id,
                    "u": user_id,
                    "l": body.language,
                    "c": body.category,
                    "m": body.message,
                    "st": body.step_id,
                },  # fmt: skip
            )
        ).one()
    job_id = await jobs.enqueue("roadmap_revise", user_id, body.language, {"trigger": "feedback"},
                                f"feedback:{body.feedback_id}")  # fmt: skip
    return FeedbackAccepted(feedback_id=str(row.id), job_id=job_id)


@router.get("/jobs/{job_id}")
async def get_job(job_id: uuid.UUID) -> JobStatus:
    async with system_session() as s:
        r = (await s.execute(text("SELECT * FROM planner_jobs WHERE id = :id"), {"id": job_id})).first()
    if r is None:
        raise HTTPException(404, "no such job")
    return JobStatus(
        job_id=str(r.id), type=r.type, status=r.status, error=r.error, result_version=r.result_version
    )
