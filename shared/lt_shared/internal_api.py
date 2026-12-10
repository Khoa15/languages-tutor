"""Pydantic contracts of the internal Tutor <-> Planner API (/internal/v1).

Both services import these models so the contract cannot drift. Tutor never sends document
content or chat history to the Planner: only profile data and document metadata."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
Skill = Literal["speaking", "listening", "reading", "writing", "grammar", "vocabulary"]
Activity = Literal["lesson", "conversation", "quiz", "reading"]
Scenario = Literal["interview", "meeting", "pitch", "free"]

SERVICE_TOKEN_HEADER = "X-Service-Token"
IDEMPOTENCY_HEADER = "Idempotency-Key"
SIGNATURE_HEADER = "X-Planner-Signature"


class Goal(BaseModel):
    title: str
    target_level: Level | None = None
    deadline: date | None = None


class DocumentMeta(BaseModel):
    document_id: str
    title: str
    topics: list[str] = []
    level: Level | None = None
    required: bool = False


class LearnerSnapshot(BaseModel):
    language: str = "en"
    level: Level
    self_level: Level | None = None
    test_level: Level | None = None
    native_language: str = "vi"
    interests: list[str] = []
    goals: list[Goal] = []
    sessions_per_week: int = Field(default=3, ge=1, le=14)
    minutes_per_session: int = Field(default=30, ge=5, le=240)
    documents: list[DocumentMeta] = []


class CreateRoadmapRequest(BaseModel):
    user_id: str
    language: str = "en"


class JobAccepted(BaseModel):
    job_id: str


class FeedbackRequest(BaseModel):
    feedback_id: str  # Tutor's user_feedback.id (dedup key)
    language: str = "en"
    category: Literal["pace", "difficulty", "topic", "goal", "other"]
    message: str = Field(max_length=2000)
    step_id: str | None = None


class FeedbackAccepted(BaseModel):
    feedback_id: str
    job_id: str


class ProgressEvent(BaseModel):
    event_id: str
    type: Literal[
        "question_answered", "conversation_finished", "writing_assessed", "step_completed", "session_finished"
    ]
    language: str = "en"
    step_id: str | None = None
    occurred_at: datetime
    data: dict = {}


class ProgressBatch(BaseModel):
    events: list[ProgressEvent]


class Step(BaseModel):
    id: str
    index: int
    skill: str
    topic: str
    level: Level
    activity: Activity
    scenario: Scenario | None = None
    objectives: list[str] = []
    status: Literal["todo", "in_progress", "done"] = "todo"
    cefr_description: str | None = None


class Milestone(BaseModel):
    id: str
    index: int
    title: str
    target_level: Level
    due_date: date | None = None
    criteria: str | None = None
    steps: list[Step]


class RoadmapOut(BaseModel):
    roadmap_id: str
    language: str
    version: int
    trigger: str
    reason: str
    rationale: str
    created_at: datetime
    milestones: list[Milestone]
    status: Literal["active"] = "active"


class VersionSummary(BaseModel):
    version: int
    trigger: str
    reason: str
    rationale: str
    created_at: datetime


class JobStatus(BaseModel):
    job_id: str
    type: str
    status: Literal["queued", "running", "done", "failed"]
    error: str | None = None
    result_version: int | None = None


class PlannerEvent(BaseModel):
    """Webhook body sent by the Planner to /internal/v1/planner-events (signed)."""

    event_id: str
    type: Literal["roadmap.created", "roadmap.revised", "job.failed", "feedback.dismissed"]
    user_id: str
    language: str = "en"
    job_id: str | None = None
    version: int | None = None
    feedback_id: str | None = None
    reason: str | None = None
