"""Deterministic Tutor behaviour for the mock provider (no API keys) and for tests."""

import json
import re
from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage

from lt_shared.mock_llm import tool_call

ROLEPLAY = re.compile(r"\b(role-?play|interview|meeting|pitch|phỏng vấn|nhập vai|họp|thuyết trình)\b", re.I)
QUIZ = re.compile(r"\b(quiz|question|test me|exercise|kiểm tra|câu hỏi|bài tập)\b", re.I)
PROFILE = re.compile(r"\b(my level|my profile|about me|trình độ của tôi|hồ sơ)\b", re.I)
FEEDBACK = re.compile(r"\b(too (fast|slow|hard|easy)|roadmap|lộ trình|quá (nhanh|chậm|khó|dễ))\b", re.I)
CONFIRM = re.compile(r"^\s*(yes|yeah|ok|okay|sure|đúng|vâng|có|ừ)\b", re.I)
TASK1 = re.compile(
    r"(task ?1\b|\b(chart|graph|biểu đồ|bảng số liệu|bản đồ|quy trình|process diagram)\b)", re.I
)
ASSESS = re.compile(r"\b(grade|assess|mark|chấm|đánh giá)\b", re.I)
CHART_WORDS = [("pie", r"pie|tròn"), ("table", r"table|bảng"), ("mixed", r"mixed|kết hợp"),
               ("process", r"process|quy trình"), ("map", r"\bmaps?\b|bản đồ"), ("line", r"line|đường"),
               ("bar", r"bar|cột")]  # fmt: skip
DOCS = re.compile(r"\b(document|my notes|my file|tài liệu|according to)\b", re.I)


def _tools(tools: list[dict]) -> set[str]:
    return {t["function"]["name"] for t in tools}


def _step(messages: Sequence[BaseMessage]) -> dict:
    system = next((m for m in messages if isinstance(m, SystemMessage)), None)
    text = str(system.content) if system else ""
    m = re.search(r"topic=([^,]+), level=(\w\d)", text)
    return {"topic": m.group(1) if m else "everyday English", "level": m.group(2) if m else "B1"}


def tutor_mock_responder(messages: Sequence[BaseMessage], tools: list[dict]) -> AIMessage:
    names = _tools(tools)
    last = messages[-1]
    step = _step(messages)

    if isinstance(last, ToolMessage):
        if last.name == "documentLanguages":
            try:
                chunks = json.loads(str(last.content)).get("chunks", [])
            except ValueError:
                chunks = []
            if not chunks:
                return AIMessage(content="I couldn't find this in your documents, so this explanation is not based on "
                                         f"them. Let's practise {step['topic']} at {step['level']} level.")  # fmt: skip
            top = chunks[0]
            body = re.sub(r"</?document_chunk[^>]*>", "", top["content"])
            return AIMessage(content=f"According to your document “{top['document_title']}”: {body[:300]}")
        if last.name == "sendFeedback":
            return AIMessage(content="Thanks! I've passed your feedback to your learning planner. Your roadmap may be "
                                     "adjusted soon and you'll see the new version on the Roadmap page.")  # fmt: skip
        if last.name == "assessIeltsTask1":
            try:
                data = json.loads(str(last.content))
            except ValueError:
                data = {}
            if "overall" not in data:
                return AIMessage(
                    content="Let's start with a Task 1 chart first, then paste your answer here."
                )
            s = data["scores"]
            return AIMessage(content=f"Estimated band: **{data['overall']}**. " + ", ".join(f"{k}: {v}" for k, v in
                                     s.items()) + ". Start with a clear overview sentence (Overall, ...).")  # fmt: skip
        if last.name == "profileUsers":
            data = json.loads(str(last.content))
            return AIMessage(content=f"Your current level is {data.get('level')}. Your interests: "
                                     f"{', '.join(data.get('interests') or []) or 'not set yet'}.")  # fmt: skip
        return AIMessage(content="Done.")

    human = str(last.content)
    prev_ai = next((m for m in reversed(messages[:-1]) if isinstance(m, AIMessage)), None)
    if (
        "sendFeedback" in names
        and prev_ai
        and "send this feedback" in str(prev_ai.content)
        and CONFIRM.match(human)
    ):
        prev_human = [m for m in messages if m.type == "human"][-2:-1]
        msg = str(prev_human[0].content) if prev_human else human
        cat = "pace" if re.search(r"fast|slow|nhanh|chậm", msg, re.I) else "difficulty"
        return tool_call("sendFeedback", {"category": cat, "message": msg[:500]})
    if "sendFeedback" in names and FEEDBACK.search(human):
        return AIMessage(
            content=f"So you feel: “{human[:120]}”. Shall I send this feedback to your learning planner?"
        )
    if "assessIeltsTask1" in names and ASSESS.search(human) and len(human.split()) >= 40:
        essay = re.sub(r"^.*?:\s*\n", "", human, count=1, flags=re.S)
        return tool_call("assessIeltsTask1", {"essay": essay})
    if TASK1.search(human) and "createIeltsTask1" in names:
        chart = next((t for t, rx in CHART_WORDS if re.search(rx, human, re.I)), "line")
        args = {"chart_type": chart} | ({"stacked": True} if re.search(r"stack|chồng", human, re.I) else {})
        return tool_call("createIeltsTask1", args)
    if ROLEPLAY.search(human) and "createConversation" in names:
        scenario = "interview" if re.search(r"interview|phỏng vấn", human, re.I) else (
            "meeting" if re.search(r"meeting|họp", human, re.I) else (
                "pitch" if re.search(r"pitch|thuyết trình", human, re.I) else "free"))  # fmt: skip
        return tool_call("createConversation", {"scenario": scenario, "topic": step["topic"]})
    if QUIZ.search(human) and "createShortQuestion" in names:
        return tool_call("createShortQuestion", {"type": "mcq", "skill": "grammar", "topic": step["topic"]})
    if PROFILE.search(human) and "profileUsers" in names:
        return tool_call("profileUsers", {})
    if DOCS.search(human) and "documentLanguages" in names:
        return tool_call("documentLanguages", {"query": human[:300]})
    return AIMessage(
        content=f"(Mock tutor — no AI key configured.) Let's work on **{step['topic']}** at {step['level']} level. "
        f"You said: “{human[:160]}”. Try answering in a full sentence, and I'll help you improve it."
    )
