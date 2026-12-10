"""Deterministic chat model used when no provider key is configured (and in tests).

A `responder(messages, tools) -> AIMessage` decides the reply; the default echoes a short
helpful sentence. Streaming yields the content word by word so SSE paths are exercised."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool


def default_responder(messages: Sequence[BaseMessage], tools: list[dict]) -> AIMessage:
    last = next((m for m in reversed(messages) if m.type == "human"), None)
    text = last.content if last is not None else ""
    return AIMessage(content=f"(mock) I received: {str(text)[:200]}")


def tool_call(name: str, args: dict[str, Any]) -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:12]}"}]
    )


class MockChatModel(BaseChatModel):
    responder: Callable[..., AIMessage] | None = None
    bound_tools: list[dict] = []

    @property
    def _llm_type(self) -> str:
        return "mock"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any):  # type: ignore[override]
        converted = [convert_to_openai_tool(t) for t in tools]
        return self.model_copy(update={"bound_tools": converted})

    def _respond(self, messages: list[BaseMessage]) -> AIMessage:
        responder = self.responder or default_responder
        return responder(messages, self.bound_tools)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._respond(messages)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        msg = self._respond(messages)
        if msg.tool_calls:
            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content="",
                    tool_call_chunks=[
                        {"name": tc["name"], "args": _json(tc["args"]), "id": tc["id"], "index": i}
                        for i, tc in enumerate(msg.tool_calls)
                    ],
                )
            )
            return
        words = str(msg.content).split(" ")
        for i, w in enumerate(words):
            piece = w if i == len(words) - 1 else w + " "
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=piece))
            if run_manager:
                run_manager.on_llm_new_token(piece, chunk=chunk)
            yield chunk

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        # MOCK_LLM_DELAY_MS simulates provider latency per streamed word (dev realism, barge-in tests).
        delay = float(os.environ.get("MOCK_LLM_DELAY_MS", "0")) / 1000
        for chunk in self._stream(messages, stop, None, **kwargs):
            await asyncio.sleep(delay)  # also a cancellation point when delay is 0
            if run_manager and isinstance(chunk.message.content, str) and chunk.message.content:
                await run_manager.on_llm_new_token(chunk.message.content, chunk=chunk)
            yield chunk


def _json(obj: Any) -> str:
    import json

    return json.dumps(obj)
