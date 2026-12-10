import uuid
from datetime import date, timedelta

from sqlalchemy import text

from lt_shared.signing import sign, verify
from planner import jobs
from planner.agent.plan import PlanDraft, generate_plan, validate_plan
from planner.db import system_session

SNAP = {"language": "en", "level": "B1", "interests": ["technology"], "sessions_per_week": 3,
        "goals": [{"title": "Pass a job interview in English", "target_level": "B2",
                   "deadline": (date.today() + timedelta(weeks=12)).isoformat()}],
        "documents": [{"document_id": str(uuid.uuid4()), "title": "My CV", "topics": ["software engineering"]}]}  # fmt: skip


async def run_all_jobs() -> None:
    while (row := await jobs.claim_job()) is not None:
        await jobs.run_job(row)


async def outbox(user_id: str) -> list[dict]:
    async with system_session() as s:
        rows = (await s.execute(text("SELECT payload FROM webhook_outbox WHERE user_id = :u ORDER BY created_at"),
                                {"u": user_id})).all()  # fmt: skip
    return [r.payload for r in rows]


async def create(api, snapshot=SNAP) -> str:
    uid = str(uuid.uuid4())
    assert (await api.put(f"/internal/v1/learners/{uid}", json=snapshot)).status_code == 204
    r = await api.post(
        "/internal/v1/roadmaps", json={"user_id": uid, "language": "en"}, headers={"Idempotency-Key": uid}
    )
    assert r.status_code == 202
    # idempotent: same key -> same job
    r2 = await api.post(
        "/internal/v1/roadmaps", json={"user_id": uid, "language": "en"}, headers={"Idempotency-Key": uid}
    )
    assert r2.json()["job_id"] == r.json()["job_id"]
    await run_all_jobs()
    assert (await api.get(f"/internal/v1/jobs/{r.json()['job_id']}")).json()["status"] == "done"
    return uid


async def test_requires_service_token(app):
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://planner") as c:
        assert (await c.get(f"/internal/v1/learners/{uuid.uuid4()}/roadmaps/en")).status_code == 401
        assert (await c.get(f"/internal/v1/learners/{uuid.uuid4()}/roadmaps/en",
                            headers={"X-Service-Token": "wrong"})).status_code == 401  # fmt: skip


async def test_initial_roadmap_job_and_webhook(api):
    uid = await create(api)
    rm = (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en")).json()
    assert rm["version"] == 1 and rm["trigger"] == "initial"
    levels = [m["target_level"] for m in rm["milestones"]]
    assert levels[0] == "B1" and levels[-1] == "B2"
    assert all(m["due_date"] <= SNAP["goals"][0]["deadline"] for m in rm["milestones"])
    acts = {s["activity"] for m in rm["milestones"] for s in m["steps"]}
    assert "conversation" in acts  # career template
    step = (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en/next-step")).json()
    assert step["status"] == "todo" and step["cefr_description"].startswith("B1")
    events = await outbox(uid)
    assert events[-1]["type"] == "roadmap.created" and events[-1]["version"] == 1


async def test_progress_dedup_and_feedback_revision_keeps_done_steps(api):
    uid = await create(api)
    rm = (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en")).json()
    first = rm["milestones"][0]["steps"][0]
    ev = {"event_id": str(uuid.uuid4()), "type": "step_completed", "step_id": first["id"],
          "occurred_at": "2026-12-01T10:00:00Z", "data": {"skill": first["skill"]}}  # fmt: skip
    r = await api.post(f"/internal/v1/learners/{uid}/progress-events", json={"events": [ev, ev]})
    assert r.json()["new"] == 1
    r = await api.post(f"/internal/v1/learners/{uid}/progress-events", json={"events": [ev]})
    assert r.json()["new"] == 0
    nxt = (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en/next-step")).json()
    assert nxt["id"] != first["id"]

    fid = str(uuid.uuid4())
    r = await api.post(f"/internal/v1/learners/{uid}/feedback",
                       json={"feedback_id": fid, "category": "pace", "message": "The roadmap is too fast for me"})  # fmt: skip
    assert r.status_code == 202
    await run_all_jobs()
    rm2 = (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en")).json()
    assert rm2["version"] == 2 and rm2["trigger"] == "feedback"
    done = [s for m in rm2["milestones"] for s in m["steps"] if s["status"] == "done"]
    assert len(done) == 1 and done[0]["topic"] == first["topic"]
    old = (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en", params={"version": 1})).json()
    assert old["version"] == 1  # history is kept
    versions = (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en/versions")).json()
    assert [v["version"] for v in versions] == [2, 1]
    assert (await outbox(uid))[-1]["type"] == "roadmap.revised"


async def test_feedback_without_actionable_change_is_dismissed(api):
    uid = await create(api)
    fid = str(uuid.uuid4())
    await api.post(
        f"/internal/v1/learners/{uid}/feedback",
        json={"feedback_id": fid, "category": "other", "message": "hello"},
    )
    await run_all_jobs()
    ev = (await outbox(uid))[-1]
    assert ev["type"] == "feedback.dismissed" and ev["feedback_id"] == fid
    assert (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en")).json()["version"] == 1


async def test_delete_learner(api):
    uid = await create(api)
    assert (await api.delete(f"/internal/v1/learners/{uid}")).status_code == 204
    assert (await api.get(f"/internal/v1/learners/{uid}/roadmaps/en")).status_code == 404


def test_constraints_reject_bad_plans():
    plan = generate_plan(SNAP)
    assert validate_plan(plan, SNAP) == []
    bad = PlanDraft(**plan.model_dump())
    bad.milestones[0].target_level = "C2"
    assert any("jumps" in p for p in validate_plan(bad, SNAP))
    bad = PlanDraft(**plan.model_dump())
    bad.milestones[-1].due_date = date.today() + timedelta(weeks=52)
    assert any("deadline" in p for p in validate_plan(bad, SNAP))
    bad = PlanDraft(**plan.model_dump())
    bad.milestones[0].steps[0].activity = "homework"
    assert any("not teachable" in p for p in validate_plan(bad, SNAP))


def test_no_goal_plan_targets_next_level():
    snap = {"level": "A1", "sessions_per_week": 2, "goals": [], "interests": []}
    plan = generate_plan(snap)
    assert plan.milestones[-1].target_level == "A2" and validate_plan(plan, snap) == []


def test_webhook_signature():
    body = b'{"a":1}'
    h = sign("s3cret", body)
    assert verify("s3cret", body, h)
    assert not verify("other", body, h)
    assert not verify("s3cret", b'{"a":2}', h)
    assert not verify("s3cret", body, sign("s3cret", body, timestamp=1))
