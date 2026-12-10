import asyncio
import uuid

from tests.sse import chat
from tutor.agent.tools import tutor_tools
from tutor.services import chat as chat_service


async def _session(u) -> str:
    r = await u.post("/api/v1/chat/sessions", json={})
    assert r.status_code == 201
    return r.json()["id"]


async def test_plain_chat_streams_and_persists(make_user):
    u = await make_user("B1")
    sid = await _session(u)
    events = await chat(u, sid, "Hello, can you help me with small talk?")
    kinds = [e for e, _ in events]
    assert kinds.count("token") > 3 and kinds[-1] == "done"
    text = "".join(d["text"] for e, d in events if e == "token")
    assert "Mock tutor" in text and "B1" in text  # taught from the CEFR fallback step at the learner's level
    s = (await u.get(f"/api/v1/chat/sessions/{sid}")).json()
    assert [m["role"] for m in s["messages"]] == ["user", "assistant"]
    assert s["title"].startswith("Hello")
    # second turn keeps history in the checkpointer thread
    events = await chat(u, sid, "Thanks!")
    assert events[-1][0] == "done"
    assert len((await u.get(f"/api/v1/chat/sessions/{sid}")).json()["messages"]) == 4


async def test_short_question_card_and_answer(make_user, owner_sql):
    u = await make_user("A2")
    sid = await _session(u)
    events = await chat(u, sid, "Can you quiz me?")
    assert ("tool_start", {"name": "createShortQuestion", "label": "Đang tạo câu hỏi…"}) in events
    card = next(d for e, d in events if e == "card")
    assert card["kind"] == "question" and card["type"] == "mcq"
    assert "answer_key" not in card and "answer" not in str(card.keys())
    key = owner_sql("SELECT answer_key FROM short_questions WHERE id = %(id)s", {"id": card["id"]})[0][0][
        "index"
    ]
    r = await u.post(f"/api/v1/questions/{card['id']}/answers", json={"answer": key})
    assert r.status_code == 200 and r.json()["result"]["correct"] is True
    msgs = (await u.get(f"/api/v1/chat/sessions/{sid}")).json()["messages"]
    assert msgs[-1]["role"] == "event" and "đúng" in msgs[-1]["content"]
    assert msgs[-2]["cards"][0]["id"] == card["id"]


async def test_roleplay_card_and_finish(make_user):
    u = await make_user("B2")
    sid = await _session(u)
    events = await chat(u, sid, "Let's practise a job interview")
    card = next(d for e, d in events if e == "card")
    assert card["kind"] == "conversation" and card["scenario"] == "interview" and card["level"] == "B2"
    assert len(card["key_phrases"]) == 5
    await chat(u, sid, "I have five years of experience as a developer.")
    r = await u.post(f"/api/v1/conversations/{card['id']}/finish")
    assert r.status_code == 200 and r.json()["status"] == "finished" and r.json()["summary"]


async def test_rating(make_user):
    u = await make_user()
    sid = await _session(u)
    events = await chat(u, sid, "hi")
    mid = events[-1][1]["message_id"]
    assert (await u.post(f"/api/v1/chat/messages/{mid}/rating", json={"rating": 1})).status_code == 204
    assert (await u.get(f"/api/v1/chat/sessions/{sid}")).json()["messages"][1]["rating"] == 1


async def test_chat_idor_returns_404(make_user):
    a, b = await make_user(), await make_user()
    sid = await _session(b)
    events = await chat(b, sid, "quiz me please")
    qid = next(d for e, d in events if e == "card")["id"]
    mid = events[-1][1]["message_id"]
    assert (await a.get(f"/api/v1/chat/sessions/{sid}")).status_code == 404
    assert (await a.post(f"/api/v1/chat/sessions/{sid}/messages", json={"content": "hi"})).status_code == 404
    assert (await a.delete(f"/api/v1/chat/sessions/{sid}")).status_code == 404
    assert (await a.get(f"/api/v1/questions/{qid}")).status_code == 404
    assert (await a.post(f"/api/v1/questions/{qid}/answers", json={"answer": 0})).status_code == 404
    assert (await a.post(f"/api/v1/chat/messages/{mid}/rating", json={"rating": -1})).status_code == 404
    assert all(s["id"] != sid for s in (await a.get("/api/v1/chat/sessions")).json())


def test_tools_never_expose_identity_to_the_llm():
    for t in tutor_tools():
        schema = t.tool_call_schema.model_json_schema()
        props = set(schema.get("properties", {}))
        assert not props & {"user_id", "state", "session_id", "tenant_id"}, (t.name, props)


async def test_cancel_saves_partial_answer(make_user, monkeypatch):
    from langchain_core.messages import AIMessage

    from tutor.agent import graph

    monkeypatch.setattr(
        graph, "tutor_mock_responder", lambda m, t: AIMessage(content=" ".join(["word"] * 400))
    )
    u = await make_user()
    sid = uuid.UUID(await _session(u))
    tokens = []
    task: asyncio.Task | None = None

    def emit(event, data):
        if event == "token":
            tokens.append(data["text"])
            if len(tokens) == 5 and task:
                task.cancel()

    task = asyncio.create_task(chat_service.run_turn(uuid.UUID(u.id), sid, "tell me a long story", emit))
    try:
        await task
    except asyncio.CancelledError:
        pass
    msgs = (await u.get(f"/api/v1/chat/sessions/{sid}")).json()["messages"]
    assert msgs[-1]["role"] == "assistant" and msgs[-1]["interrupted"] is True
    assert 0 < len(msgs[-1]["content"].split()) < 400


async def test_delete_session(make_user):
    u = await make_user()
    sid = await _session(u)
    await chat(u, sid, "hello")
    assert (await u.delete(f"/api/v1/chat/sessions/{sid}")).status_code == 204
    assert (await u.get(f"/api/v1/chat/sessions/{sid}")).status_code == 404
