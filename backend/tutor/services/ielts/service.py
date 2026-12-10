"""IELTS Writing Task 1 practice: create a chart task, store it per user and session, assess answers.

Tasks and submissions live in tables with Row-Level Security (owner = app.user_id), so a learner
can only ever see and be graded against their own charts."""

import json
import random
import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import text

from tutor.config import get_settings
from tutor.db import user_session
from tutor.errors import ApiError, not_found
from tutor.services import progress
from tutor.services.ielts import bank, grading
from tutor.services.ielts.charts import CHART_TYPES, MIN_WORDS, TIME_MINUTES, ChartSpec, prompt_text
from tutor.services.llm import cheap_json

MAX_ESSAY_CHARS = 6000

SPEC_GUIDE = """Return one JSON object (a chart for IELTS Academic Writing Task 1) with fields:
chart_type (given), title (short), description (completes "The <chart> below shows ...", e.g. "the percentage of households with internet access in three countries between 2000 and 2020"),
unit ("%", "million people", "US$", ...), x_label, y_label,
- line | bar | mixed: categories (2-12 labels, e.g. years), series [{name, values (one number per category), mark ("bar" or "line", only for mixed: at least one of each, all on the SAME unit)}], stacked (bar only, bool). 1-4 series.
- pie: categories (3-6 slices), series = one entry per pie (1-3 pies, e.g. two years), values in % adding up to 100.
- table: table {columns (2-5), rows [{label, values (one number per column)}] (4-8 rows)}.
- process: stages [{label, detail}] (5-10 stages), cyclic (bool).
- map: maps [{label (year), features [{name, kind (building|housing|road|green|water|facility|other), x, y, w, h (0-100 grid)}]}] (2 maps, clear additions/removals).
Use realistic, plausible numbers with clear trends, one notable peak or exception, and comparisons worth reporting. The data is fictional practice data."""


def public_card(row, submission: dict | None = None, attempts: int = 0) -> dict[str, Any]:
    return {
        "kind": "ielts_task1",
        "id": str(row.id),
        "chart_type": row.chart_type,
        "level": row.level,
        "topic": row.topic,
        "prompt": row.prompt,
        "spec": row.spec,
        "min_words": MIN_WORDS,
        "time_minutes": TIME_MINUTES,
        "attempts": attempts,
        "submission": submission,
    }


def _submission_out(r) -> dict[str, Any]:
    return {"id": str(r.id), "essay": r.essay, "created_at": r.created_at.isoformat(), **r.result}


async def _chart_from_ai(
    user_id, chart_type: str, topic: str | None, level: str, stacked: bool | None
) -> ChartSpec | None:
    gen = await cheap_json(
        user_id,
        "You create original IELTS Academic Writing Task 1 visuals. " + SPEC_GUIDE,
        f"chart_type={chart_type}; topic={topic or 'any typical IELTS topic'}; learner level={level}"
        + (f"; stacked={stacked}" if stacked is not None and chart_type == "bar" else ""),
    )
    if not gen:
        return None
    gen["chart_type"] = chart_type
    gen.pop("version", None)
    gen["note"] = "Fictional data for practice"
    try:
        return ChartSpec.model_validate(gen)
    except ValidationError:
        return None


async def create_task(user_id: uuid.UUID | str, session_id: str | None, chart_type: str, topic: str | None,
                      level: str, stacked: bool | None = None) -> dict[str, Any]:  # fmt: skip
    if chart_type not in CHART_TYPES:
        raise ApiError(422, "invalid_chart_type", f"chart_type must be one of {', '.join(CHART_TYPES)}")
    spec = await _chart_from_ai(user_id, chart_type, topic, level, stacked)
    source = "ai"
    if spec is None:
        spec = bank.generate(chart_type, topic, random.SystemRandom().randrange(2**31), stacked)
        source = "bank"
    prompt = prompt_text(spec)
    async with user_session(user_id) as s:
        row = (
            await s.execute(
                text(
                    "INSERT INTO ielts_task1_tasks (user_id, session_id, chart_type, level, topic, prompt, spec, source) "
                    "VALUES (:u, :s, :t, :l, :tp, :p, CAST(:spec AS jsonb), :src) RETURNING *"
                ),
                {
                    "u": user_id,
                    "s": session_id,
                    "t": chart_type,
                    "l": level,
                    "tp": topic or spec.title,
                    "p": prompt,
                    "spec": spec.model_dump_json(),
                    "src": source,
                },  # fmt: skip
            )
        ).one()
    return public_card(row)


async def _load(s, task_id) -> Any:
    row = (await s.execute(text("SELECT * FROM ielts_task1_tasks WHERE id = :id"), {"id": task_id})).first()
    if row is None:
        raise not_found("task")
    return row


async def get_task(user_id: uuid.UUID, task_id: uuid.UUID) -> dict[str, Any]:
    async with user_session(user_id) as s:
        row = await _load(s, task_id)
        subs = (
            await s.execute(
                text("SELECT * FROM ielts_task1_submissions WHERE task_id = :t ORDER BY created_at DESC"),
                {"t": task_id},
            )
        ).all()
    return public_card(row, _submission_out(subs[0]) if subs else None, len(subs))


async def latest_task_id(user_id: uuid.UUID | str, session_id: str | None) -> str | None:
    if not session_id:
        return None
    async with user_session(user_id) as s:
        r = (
            await s.execute(
                text(
                    "SELECT id FROM ielts_task1_tasks WHERE session_id = :s ORDER BY created_at DESC LIMIT 1"
                ),
                {"s": session_id},
            )
        ).first()
    return str(r.id) if r else None


async def assess(user_id: uuid.UUID | str, task_id: uuid.UUID | str, essay: str) -> dict[str, Any]:
    """Grade an answer on the exact chart of this task, store it, and record learning progress."""
    essay = (essay or "").strip()
    if grading.word_count(essay) < 20:
        raise ApiError(422, "essay_too_short", "Write at least 20 words before asking for an assessment")
    if len(essay) > MAX_ESSAY_CHARS:
        raise ApiError(422, "essay_too_long", f"Essay is longer than {MAX_ESSAY_CHARS} characters")
    try:
        task_uuid = uuid.UUID(str(task_id))
    except ValueError as exc:
        raise not_found("task") from exc
    async with user_session(user_id) as s:
        row = await _load(s, task_uuid)
    spec = ChartSpec.model_validate(row.spec)
    system, prompt = grading.grading_prompt(spec, row.prompt, essay)
    gen = await cheap_json(user_id, system, prompt, model_spec=get_settings().llm_tutor, timeout=90)
    result = grading.merge_llm(spec, row.prompt, essay, gen)
    async with user_session(user_id) as s:
        sub = (
            await s.execute(
                text(
                    "INSERT INTO ielts_task1_submissions (user_id, task_id, essay, word_count, overall, result) "
                    "VALUES (:u, :t, :e, :w, :o, CAST(:r AS jsonb)) RETURNING *"
                ),
                {
                    "u": user_id,
                    "t": task_uuid,
                    "e": essay,
                    "w": result["word_count"],
                    "o": result["overall"],
                    "r": json.dumps(result, ensure_ascii=False),
                },  # fmt: skip
            )
        ).one()
        n = (
            await s.execute(
                text("SELECT count(*) FROM ielts_task1_submissions WHERE task_id = :t"), {"t": task_uuid}
            )
        ).scalar_one()
        await progress.record(s, user_id, "writing_assessed",
                              {"exam": "ielts", "task": "task1", "task_id": str(task_uuid), "chart_type": row.chart_type,
                               "level": row.level, "overall": result["overall"], "scores": result["scores"],
                               "word_count": result["word_count"]})  # fmt: skip
    return {"card": public_card(row, _submission_out(sub), n),
            "session_id": str(row.session_id) if row.session_id else None, "result": result}  # fmt: skip
