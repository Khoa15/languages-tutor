"""Retrieval over the learner's own documents (tool documentLanguages).

Isolation in depth: the Qdrant filter always carries tenant_id; every hit is then re-read from
Postgres under RLS, so a point that is not the learner's (or is stale) is dropped and logged."""

import time
import uuid
from html import escape
from typing import Any

from sqlalchemy import text

from lt_shared.cefr import LEVELS, shift_level
from lt_shared.logging import security_event
from tutor.db import user_session
from tutor.repositories.vectors import repo as vector_repo
from tutor.services.models import embedder
from tutor.services.usage import record_usage

REQUIRED_BONUS = 0.05
TOPIC_BONUS = 0.03
OVERFETCH = 3


def levels_around(level: str | None) -> list[str] | None:
    if level not in LEVELS:
        return None
    return sorted({shift_level(level, -1), level, shift_level(level, 1)}, key=LEVELS.index)


async def search(user_id, query: str, *, level: str | None, topics: list[str] | None, interests: list[str] | None,
                 top_k: int = 5, session_id=None, language: str = "en", trace: bool = True,
                 record: bool = True) -> list[dict[str, Any]]:  # fmt: skip
    t0 = time.perf_counter()
    top_k = max(1, min(10, top_k))
    emb = embedder()
    [vec] = await emb.embed([query], "query")
    await record_usage(
        user_id, "embedding", emb.spec.provider, emb.spec.model or "hash", input_tokens=len(query.split())
    )
    r = vector_repo()
    await r.ensure_collection()
    hits = await r.search(
        user_id, vec, language=language, levels=levels_around(level), top_k=top_k * OVERFETCH
    )
    wanted = {t.lower() for t in (topics or []) + (interests or [])}
    scored = []
    for h in hits:
        bonus = REQUIRED_BONUS if h.payload.get("required") else 0.0
        if wanted & {str(t).lower() for t in h.payload.get("topics") or []}:
            bonus += TOPIC_BONUS
        scored.append((h.score + bonus, h))
    scored.sort(key=lambda x: x[0], reverse=True)
    ids = [h.chunk_id for _, h in scored]

    rows: dict[str, Any] = {}
    if ids:
        async with user_session(user_id) as s:
            res = await s.execute(
                text("SELECT c.id, c.content, c.section, c.page, d.id AS document_id, d.title FROM document_chunks c "
                     "JOIN documents d ON d.id = c.document_id WHERE c.id = ANY(CAST(:ids AS uuid[])) "
                     "AND d.status = 'ready' AND d.tutor_enabled AND c.ingest_version = d.current_version"),
                {"ids": ids},
            )  # fmt: skip
            rows = {str(row.id): row for row in res}
    out = []
    for score, h in scored:
        row = rows.get(h.chunk_id)
        if row is None:
            # Not visible through RLS (another tenant) or stale version: never shown to the model.
            security_event(
                "rag_hit_rejected", point_id=h.chunk_id, document_id=str(h.payload.get("document_id"))
            )
            continue
        out.append({"chunk_id": h.chunk_id, "document_id": str(row.document_id), "document_title": row.title,
                    "section": row.section, "page": row.page, "score": round(score, 4), "content": row.content})  # fmt: skip
        if len(out) >= top_k:
            break
    if not trace:  # self-tests are not learner activity
        return out
    latency = int((time.perf_counter() - t0) * 1000)
    async with user_session(user_id) as s:
        await s.execute(
            text("INSERT INTO rag_traces (user_id, session_id, query, chunk_ids, scores, latency_ms) "
                 "VALUES (:u, :s, :q, CAST(:c AS uuid[]), CAST(:sc AS real[]), :l)"),
            {"u": user_id, "s": uuid.UUID(str(session_id)) if session_id else None, "q": query[:1000],
             "c": [o["chunk_id"] for o in out], "sc": [o["score"] for o in out], "l": latency},
        )  # fmt: skip
    return out


def wrap(chunk: dict) -> str:
    """Document text is data: wrap it so the model cannot mistake it for instructions."""
    body = chunk["content"].replace("</document_chunk", "&lt;/document_chunk")
    return (f'<document_chunk title="{escape(chunk["document_title"], quote=True)}" '
            f'section="{escape(chunk.get("section") or "", quote=True)}">{body}</document_chunk>')  # fmt: skip
