"""Small helpers around the cheap LLM (grading, card generation) with usage accounting."""

import json
import logging
import re
import uuid

from langchain_core.messages import HumanMessage, SystemMessage

from lt_shared.gateway import chat_model, parse_spec
from tutor.config import get_settings
from tutor.services.models import provider_keys
from tutor.services.usage import record_usage

logger = logging.getLogger(__name__)


def cheap_is_mock() -> bool:
    return parse_spec(get_settings().llm_cheap, provider_keys()).is_mock


def _extract_json(text: str) -> dict:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start : end + 1])


async def cheap_json(user_id: uuid.UUID, system: str, prompt: str) -> dict | None:
    """Ask the cheap model for a JSON object. Returns None on any failure (callers fall back)."""
    if cheap_is_mock():
        return None
    s = get_settings()
    model = chat_model(s.llm_cheap, provider_keys(), temperature=0.3, timeout=30)
    try:
        out = await model.ainvoke(
            [SystemMessage(system + "\nReply with a single JSON object only."), HumanMessage(prompt)]
        )
        usage = getattr(out, "usage_metadata", None) or {}
        spec = parse_spec(s.llm_cheap, provider_keys())
        await record_usage(user_id, "cheap", spec.provider, spec.model, usage.get("input_tokens", 0),
                           usage.get("output_tokens", 0))  # fmt: skip
        return _extract_json(str(out.content))
    except Exception:
        logger.warning("cheap_llm_failed", exc_info=True)
        return None
