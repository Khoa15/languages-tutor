"""Seed the self-written CEFR framework into Postgres (text) and Qdrant (vectors). Idempotent."""

import hashlib
import json
import logging
import uuid

from sqlalchemy import text

from lt_shared.cefr import LEVELS, framework
from planner.db import system_session
from planner.repositories.vectors import CurriculumRepository
from planner.services.models import embedder

logger = logging.getLogger(__name__)
NS = uuid.UUID("5d1b4c62-6a51-4b5b-9d8c-0c4f8f6a1e11")


def framework_chunks(language: str = "en") -> list[dict]:
    fw = framework(language)
    chunks = []
    for level in LEVELS:
        lv = fw["levels"][level]
        chunks.append(
            {"level": level, "skill": None, "kind": "summary", "content": f"{level}: {lv['summary']}"}
        )
        for skill, desc in lv["can_do"].items():
            chunks.append(
                {"level": level, "skill": skill, "kind": "can_do", "content": f"{level} {skill}: {desc}"}
            )
        for kind in ("grammar", "vocabulary", "functions"):
            chunks.append({"level": level, "skill": None, "kind": kind,
                           "content": f"{level} {kind}: " + "; ".join(lv[kind])})  # fmt: skip
    for t in fw["roadmap_templates"]:
        chunks.append({"level": None, "skill": None, "kind": "template",
                       "content": f"Roadmap template {t['name']}: {t['note']} Activity mix: {json.dumps(t['activity_mix'])}"})  # fmt: skip
    return chunks


async def seed(language: str = "en") -> int:
    chunks = framework_chunks(language)
    digest = hashlib.sha256(json.dumps(chunks, sort_keys=True).encode()).hexdigest()
    emb = embedder()
    source = f"cefr-{language}:{emb.model_id}"
    async with system_session() as s:
        existing = (
            await s.execute(
                text("SELECT content_hash FROM curriculum_docs WHERE language = :l AND source = :s"),
                {"l": language, "s": source},
            )  # fmt: skip
        ).first()
    if existing and existing.content_hash == digest:
        await CurriculumRepository(emb.dim).ensure_collection()
        return 0
    vectors = await emb.embed([c["content"] for c in chunks], "passage")
    repo = CurriculumRepository(emb.dim)
    await repo.ensure_collection()
    points = []
    async with system_session() as s:
        await s.execute(text("DELETE FROM curriculum_docs WHERE language = :l"), {"l": language})
        doc_id = (
            await s.execute(
                text(
                    "INSERT INTO curriculum_docs (language, source, content_hash) VALUES (:l, :s, :h) RETURNING id"
                ),
                {"l": language, "s": source, "h": digest},
            )
        ).scalar_one()
        for i, (c, v) in enumerate(zip(chunks, vectors, strict=True)):
            cid = uuid.uuid5(NS, f"{language}:{i}:{c['content']}")
            await s.execute(
                text(
                    "INSERT INTO curriculum_chunks (id, doc_id, level, skill, kind, content) VALUES (:id, :d, :l, :sk, :k, :c)"
                ),
                {
                    "id": cid,
                    "d": doc_id,
                    "l": c["level"],
                    "sk": c["skill"],
                    "k": c["kind"],
                    "c": c["content"],
                },
            )
            points.append((cid, v, {"language": language, "level": c["level"] or "any", "kind": c["kind"]}))
    await repo.upsert(points)
    logger.info("curriculum_seeded", extra={"extra_fields": {"chunks": len(chunks), "language": language}})
    return len(chunks)


async def search(query: str, language: str, levels: list[str] | None, top_k: int = 6) -> list[dict]:
    emb = embedder()
    vec = (await emb.embed([query], "query"))[0]
    ids = await CurriculumRepository(emb.dim).search(
        vec, language, (levels or []) + ["any"] if levels else None, top_k
    )
    if not ids:
        return []
    async with system_session() as s:
        rows = (
            await s.execute(
                text(
                    "SELECT id, level, kind, content FROM curriculum_chunks WHERE id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": ids},
            )  # fmt: skip
        ).all()
    by_id = {str(r.id): r for r in rows}
    return [
        {"level": by_id[i].level, "kind": by_id[i].kind, "content": by_id[i].content}
        for i in ids
        if i in by_id
    ]
