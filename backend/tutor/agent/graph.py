"""Tutor graph (ReAct): load_context -> agent <-> tools, with a hard limit of 6 tool rounds.

Interactive tools (cards) end the turn. Persisting messages is done by the chat service that
drives the graph, so that a cancelled turn still saves what was generated."""

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage, trim_messages
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from lt_shared.gateway import chat_model
from tutor.agent.mock import tutor_mock_responder
from tutor.agent.prompts import build_system_prompt
from tutor.agent.tools import INTERACTIVE_TOOLS, tutor_tools
from tutor.config import get_settings
from tutor.services import context as ctx_service
from tutor.services.models import provider_keys

MAX_TOOL_ROUNDS = 6
HISTORY_MESSAGES = 40


class TutorState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    user_id: str
    session_id: str
    language: str
    mode: str  # text | voice
    context: dict[str, Any]
    tool_rounds: int


def _model():
    return chat_model(get_settings().llm_tutor, provider_keys(), temperature=0.5, timeout=60,
                      mock_responder=tutor_mock_responder)  # fmt: skip


def _history(messages: list[AnyMessage]) -> list[AnyMessage]:
    trimmed = trim_messages(messages, max_tokens=HISTORY_MESSAGES, token_counter=len, strategy="last",
                            start_on="human", include_system=False)  # fmt: skip
    return trimmed or messages[-1:]


async def load_context(state: TutorState) -> dict:
    context = await ctx_service.load_context(state["user_id"], state.get("language", "en"))
    return {"context": context, "tool_rounds": 0}


async def agent(state: TutorState) -> dict:
    tools = tutor_tools()
    model = _model().bind_tools(tools)
    system = SystemMessage(build_system_prompt(state.get("context", {}), state.get("mode", "text")))
    response = await model.ainvoke([system, *_history(state["messages"])])
    return {"messages": [response]}


async def final_answer(state: TutorState) -> dict:
    """Tool budget exhausted: answer without tools."""
    system = SystemMessage(
        build_system_prompt(state.get("context", {}), state.get("mode", "text"))
        + "\n\nYou have used all tool calls for this turn. Answer the learner now without tools."
    )
    history = [m for m in _history(state["messages"]) if not isinstance(m, ToolMessage)]
    history = [m for m in history if not (isinstance(m, AIMessage) and m.tool_calls)]
    response = await _model().ainvoke([system, *history])
    return {"messages": [response]}


_tool_node = ToolNode(tutor_tools(), handle_tool_errors=True)


async def tools(state: TutorState, config) -> dict:
    out = await _tool_node.ainvoke(state, config)
    return {"messages": out["messages"], "tool_rounds": state.get("tool_rounds", 0) + 1}


def route_after_agent(state: TutorState) -> str:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools" if state.get("tool_rounds", 0) < MAX_TOOL_ROUNDS else "final_answer"
    return END


def route_after_tools(state: TutorState) -> str:
    recent = []
    for m in reversed(state["messages"]):
        if not isinstance(m, ToolMessage):
            break
        recent.append(m)
    if any(m.name in INTERACTIVE_TOOLS and m.status != "error" for m in recent):
        return END
    return "agent"


def build_graph(checkpointer=None):
    g = StateGraph(TutorState)
    g.add_node("load_context", load_context)
    g.add_node("agent", agent)
    g.add_node("tools", tools)
    g.add_node("final_answer", final_answer)
    g.add_edge(START, "load_context")
    g.add_edge("load_context", "agent")
    g.add_conditional_edges("agent", route_after_agent, ["tools", "final_answer", END])
    g.add_conditional_edges("tools", route_after_tools, ["agent", END])
    g.add_edge("final_answer", END)
    return g.compile(checkpointer=checkpointer)
