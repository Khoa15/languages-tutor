"""Tutor tools. Identity (user_id, session_id, language) is injected from graph state via
InjectedState and is never a parameter the LLM can fill."""

import json
from typing import Annotated, Literal

from langchain_core.tools import tool
from langgraph.config import get_stream_writer
from langgraph.prebuilt import InjectedState
from pydantic import Field

from tutor.services import context as ctx_service
from tutor.services import learning

Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]

# Tools that produce a card for the UI and end the turn.
INTERACTIVE_TOOLS = {"createConversation", "createShortQuestion"}


def _emit(event: dict) -> None:
    try:
        get_stream_writer()(event)
    except Exception:  # outside a streaming run (e.g. unit tests)
        pass


@tool("profileUsers")
async def profile_users(state: Annotated[dict, InjectedState]) -> str:
    """Get the current learner's profile: CEFR level (self-declared, tested, in use), interests, goals and deadlines, native language, study rhythm."""
    profile = await ctx_service.load_profile(state["user_id"], state.get("language", "en"))
    return json.dumps(profile, ensure_ascii=False)


@tool("createConversation")
async def create_conversation(
    scenario: Literal["interview", "meeting", "pitch", "free"],
    topic: Annotated[str, Field(min_length=1, max_length=120)],
    state: Annotated[dict, InjectedState],
    level: Level | None = None,
    turns: Annotated[int, Field(ge=2, le=12)] = 6,
) -> str:
    """Start a short role-play practice (job interview, meeting, idea pitch or free talk). Shows a card with roles, goals and key phrases; you then play the other role."""
    level = level or state.get("context", {}).get("profile", {}).get("level", "B1")
    card = await learning.create_conversation(
        state["user_id"], state.get("session_id"), scenario, level, topic, turns
    )
    _emit({"type": "card", "card": card})
    return json.dumps({"card_shown": True, "conversation_id": card["id"], "opening_line": card["opening_line"],
                       "tutor_role": card["tutor_role"]})  # fmt: skip


@tool("createShortQuestion")
async def create_short_question(
    type: Literal["mcq", "fill", "short_answer"],
    skill: Literal["grammar", "vocabulary", "reading", "writing", "speaking", "listening"],
    topic: Annotated[str, Field(min_length=1, max_length=120)],
    state: Annotated[dict, InjectedState],
    level: Level | None = None,
) -> str:
    """Show one quick practice question (multiple choice, fill in the blank or short answer). The answer key stays on the server; the learner answers on the card."""
    level = level or state.get("context", {}).get("profile", {}).get("level", "B1")
    card = await learning.create_short_question(
        state["user_id"], state.get("session_id"), type, skill, level, topic
    )
    _emit({"type": "card", "card": card})
    return json.dumps({"card_shown": True, "question_id": card["id"]})


def tutor_tools() -> list:
    return [profile_users, create_conversation, create_short_question]
