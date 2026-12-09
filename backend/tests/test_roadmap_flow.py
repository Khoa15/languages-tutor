"""Tutor <-> Planner end to end (in-process): outbox, jobs, signed webhooks, snapshots, LISTEN/NOTIFY."""

import asyncio
import uuid

import pytest

from lt_shared.signing import sign
from tests.sse import chat
from tutor.services import events


async def onboard(make_user, level="B1"):
    u = await make_user(level)
    await u.post("/api/v1/me/goals", json={"title": "Job interview in English", "target_level": "B2"})
    r = await u.post("/api/v1/me/onboarding/complete")
    assert r.status_code == 200
    return u


async def test_first_roadmap_then_feedback_revision(make_user, pump, owner_sql):
    u = await onboard(make_user)
    snap = (await u.get("/api/v1/me/roadmaps/en")).json()
    assert snap["status"] == "pending" and snap["roadmap"] is None
    q = events.subscribe(u.id)
    await pump()
    event, data = await asyncio.wait_for(q.get(), timeout=5)  # delivered through Postgres LISTEN/NOTIFY
    assert event == "roadmap_updated" and data["version"] == 1
    snap = (await u.get("/api/v1/me/roadmaps/en")).json()
    assert snap["status"] == "ready" and snap["version"] == 1 and snap["next_step"]["status"] == "todo"
    assert snap["roadmap"]["milestones"][-1]["target_level"] == "B2"

    # Tutor teaches today's step from the roadmap
    sid = (await u.post("/api/v1/chat/sessions", json={})).json()["id"]
    text = "".join(d["text"] for e, d in await chat(u, sid, "hello") if e == "token")
    assert snap["next_step"]["topic"] in text

    # Feedback only through the Tutor, after confirmation
    ev = await chat(u, sid, "This roadmap is too fast for me")
    assert not any(e == "tool_start" for e, _ in ev)
    ev = await chat(u, sid, "yes please")
    assert ("tool_start", {"name": "sendFeedback", "label": "Đang gửi góp ý tới Planner…"}) in ev
    await pump()
    snap = (await u.get("/api/v1/me/roadmaps/en")).json()
    assert snap["version"] == 2 and snap["roadmap"]["trigger"] == "feedback"
    fb = owner_sql("SELECT status FROM user_feedback WHERE user_id = %(u)s", {"u": u.id})
    assert fb == [("applied",)]
    hist = (await u.get("/api/v1/me/roadmaps/en/history")).json()
    assert [h["version"] for h in hist] == [2, 1]
    v1 = (await u.get("/api/v1/me/roadmaps/en/versions/1")).json()
    assert v1["version"] == 1
    events.unsubscribe(u.id, q)


async def test_progress_events_reach_planner(make_user, pump, owner_sql):
    u = await onboard(make_user)
    await pump()
    sid = (await u.post("/api/v1/chat/sessions", json={})).json()["id"]
    card = next(d for e, d in await chat(u, sid, "quiz me") if e == "card")
    await u.post(f"/api/v1/questions/{card['id']}/answers", json={"answer": 0})
    await pump()
    import psycopg

    with psycopg.connect("postgresql://planner_owner:planner_owner@localhost:5432/planner") as conn:
        rows = conn.execute(
            "SELECT type, step_id FROM progress_events WHERE user_id = %s", (u.id,)
        ).fetchall()
    snap = (await u.get("/api/v1/me/roadmaps/en")).json()
    assert rows and rows[0][0] == "question_answered"
    assert str(rows[0][1]) == snap["next_step"]["id"] or snap["version"] == 1


async def test_no_roadmap_write_api_for_users(make_user):
    u = await make_user()
    for method in ("post", "put", "patch", "delete"):
        r = await getattr(u, method)("/api/v1/me/roadmaps/en", **({"json": {}} if method != "delete" else {}))
        assert r.status_code == 405


async def test_webhook_requires_valid_signature(client):
    body = (
        b'{"event_id":"'
        + str(uuid.uuid4()).encode()
        + b'","type":"job.failed","user_id":"'
        + str(uuid.uuid4()).encode()
        + b'"}'
    )
    r = await client.post("/internal/v1/planner-events", content=body)
    assert r.status_code == 401
    r = await client.post("/internal/v1/planner-events", content=body,
                          headers={"X-Planner-Signature": sign("wrong-secret", body)})  # fmt: skip
    assert r.status_code == 401
    r = await client.post("/internal/v1/planner-events", content=body,
                          headers={"X-Planner-Signature": sign("dev-webhook-secret", body)})  # fmt: skip
    assert r.status_code == 200 and r.json()["duplicate"] is False
    r = await client.post("/internal/v1/planner-events", content=body,
                          headers={"X-Planner-Signature": sign("dev-webhook-secret", body)})  # fmt: skip
    assert r.json()["duplicate"] is True


async def test_planner_down_tutor_keeps_teaching_and_outbox_retries(make_user, pump, owner_sql):
    import httpx

    from tutor.services import outbox, planner_client

    u = await onboard(make_user)
    await pump()
    good = planner_client.client()

    def down(request):
        raise httpx.ConnectError("planner down")

    planner_client.set_client(
        httpx.AsyncClient(transport=httpx.MockTransport(down), base_url="http://planner/internal/v1")
    )
    try:
        await u.patch("/api/v1/me/profile", json={"sessions_per_week": 5})
        await outbox.dispatch_once()
        row = owner_sql("SELECT attempts, sent_at FROM planner_outbox WHERE user_id = %(u)s AND event_type = 'profile.updated'",
                        {"u": u.id})  # fmt: skip
        assert row[0][0] == 1 and row[0][1] is None
        sid = (await u.post("/api/v1/chat/sessions", json={})).json()["id"]
        ev = await chat(u, sid, "hi")
        assert ev[-1][0] == "done"
    finally:
        planner_client.set_client(good)


@pytest.mark.parametrize("level", ["A2"])
async def test_delete_account_removes_planner_data(make_user, pump, level):
    u = await onboard(make_user, level)
    await pump()
    assert (await u.delete("/api/v1/me")).status_code == 204
    owner = "postgresql://planner_owner:planner_owner@localhost:5432/planner"
    import psycopg

    await pump()
    with psycopg.connect(owner) as conn:
        n = conn.execute("SELECT count(*) FROM roadmaps WHERE user_id = %s", (u.id,)).fetchone()[0]
        m = conn.execute("SELECT count(*) FROM learners WHERE user_id = %s", (u.id,)).fetchone()[0]
    assert n == 0 and m == 0
