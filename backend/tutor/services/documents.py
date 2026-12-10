"""Personal documents: chunked uploads (8 MB parts, resumable), typed text, metadata edits, delete,
retry. Postgres is the source of truth; Qdrant follows through `vector_sync` jobs."""

import json
import math
import re
import uuid
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tutor import jobs
from tutor.db import user_session
from tutor.errors import ApiError, not_found
from tutor.services import events
from tutor.storage import storage

MAX_FILE_BYTES = 500 * 1024 * 1024
PART_SIZE = 8 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
EXTENSIONS = {"pdf": "application/pdf", "txt": "text/plain", "md": "text/markdown",
              "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}  # fmt: skip
PUBLIC_FIELDS = ("id", "kind", "title", "filename", "ext", "size_bytes", "status", "stage", "progress", "error_code",
                 "error_message", "chunk_count", "tutor_enabled", "required", "language", "level", "doc_type",
                 "topics", "created_at", "updated_at")  # fmt: skip


def _ext(filename: str) -> str:
    ext = PurePosixPath(filename.replace("\\", "/")).suffix.lower().lstrip(".")
    if ext not in EXTENSIONS:
        raise ApiError(422, "unsupported_type", "Only PDF, DOCX, TXT and MD files are supported")
    return ext


def _safe_name(filename: str) -> str:
    """Display name only (never used in a path)."""
    name = PurePosixPath(filename.replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:200]
    return name or "document"


def to_public(row) -> dict[str, Any]:
    d = {k: getattr(row, k) for k in PUBLIC_FIELDS}
    d["id"] = str(d["id"])
    return d


async def _get(s: AsyncSession, doc_id: uuid.UUID):
    row = (await s.execute(text("SELECT * FROM documents WHERE id = :id"), {"id": doc_id})).first()
    if row is None:
        raise not_found("document")
    return row


async def _start_ingest(s: AsyncSession, user_id, doc_id) -> None:
    v = (
        await s.execute(
            text(
                "UPDATE documents SET status = 'uploaded', stage = 'queued', progress = 0, error_code = NULL, "
                "error_message = NULL, ingest_version = ingest_version + 1 WHERE id = :id RETURNING ingest_version"
            ),
            {"id": doc_id},
        )  # fmt: skip
    ).scalar_one()
    await jobs.enqueue(s, "ingest", user_id, {"document_id": str(doc_id), "ingest_version": v})
    await events.notify(
        s, user_id, "document_status", {"document_id": str(doc_id), "status": "uploaded", "progress": 0}
    )


async def create_upload(user_id, filename: str, size: int, title: str | None) -> dict:
    ext = _ext(filename)
    if size <= 0 or size > MAX_FILE_BYTES:
        raise ApiError(413, "file_too_large", "Files must be between 1 byte and 500 MB")
    name = _safe_name(filename)
    parts = math.ceil(size / PART_SIZE)
    async with user_session(user_id) as s:
        doc_id = (
            await s.execute(
                text(
                    "INSERT INTO documents (user_id, title, filename, ext, mime, size_bytes) "
                    "VALUES (:u, :t, :f, :e, :m, :sz) RETURNING id"
                ),
                {
                    "u": user_id,
                    "t": (title or PurePosixPath(name).stem or name)[:200],
                    "f": name,
                    "e": ext,
                    "m": EXTENSIONS[ext],
                    "sz": size,
                },
            )  # fmt: skip
        ).scalar_one()
        upload_id = (
            await s.execute(
                text(
                    "INSERT INTO document_uploads (user_id, document_id, total_size, part_size, total_parts) "
                    "VALUES (:u, :d, :sz, :ps, :n) RETURNING id"
                ),
                {"u": user_id, "d": doc_id, "sz": size, "ps": PART_SIZE, "n": parts},
            )  # fmt: skip
        ).scalar_one()
        storage().allocate(user_id, doc_id, size)
    return {"upload_id": str(upload_id), "document_id": str(doc_id), "part_size": PART_SIZE, "total_parts": parts,
            "received_parts": []}  # fmt: skip


async def _open_upload(s: AsyncSession, upload_id: uuid.UUID):
    up = (await s.execute(text("SELECT *, expires_at < now() AS expired FROM document_uploads WHERE id = :id"),
                          {"id": upload_id})).first()  # fmt: skip
    if up is None:
        raise not_found("upload")
    if up.status != "open" or up.expired:
        raise ApiError(409, "upload_closed", "This upload is finished or expired; start a new one")
    return up


async def get_upload(user_id, upload_id: uuid.UUID) -> dict:
    async with user_session(user_id) as s:
        up = (
            await s.execute(text("SELECT * FROM document_uploads WHERE id = :id"), {"id": upload_id})
        ).first()
    if up is None:
        raise not_found("upload")
    return {"upload_id": str(up.id), "document_id": str(up.document_id), "part_size": up.part_size,
            "total_parts": up.total_parts, "received_parts": sorted(up.received_parts), "status": up.status}  # fmt: skip


async def put_part(user_id, upload_id: uuid.UUID, n: int, data: bytes) -> dict:
    async with user_session(user_id) as s:
        up = await _open_upload(s, upload_id)
        if not 1 <= n <= up.total_parts:
            raise ApiError(422, "bad_part", "Part number out of range")
        expected = up.part_size if n < up.total_parts else up.total_size - up.part_size * (up.total_parts - 1)
        if len(data) != expected:
            raise ApiError(422, "bad_part_size", f"Part {n} must be exactly {expected} bytes")
        storage().write_at(user_id, up.document_id, (n - 1) * up.part_size, data)  # idempotent: same offset
        received = (
            await s.execute(
                text(
                    "UPDATE document_uploads SET received_parts = (SELECT array_agg(DISTINCT x ORDER BY x) FROM "
                    "unnest(array_append(received_parts, :n)) x) WHERE id = :id RETURNING received_parts"
                ),
                {"n": n, "id": upload_id},
            )  # fmt: skip
        ).scalar_one()
    return {"part": n, "received": len(received), "total_parts": up.total_parts}


async def complete_upload(user_id, upload_id: uuid.UUID) -> dict:
    async with user_session(user_id) as s:
        up = await _open_upload(s, upload_id)
        missing = sorted(set(range(1, up.total_parts + 1)) - set(up.received_parts))
        if missing:
            raise ApiError(409, "missing_parts", f"Missing parts: {missing[:20]}")
        await s.execute(
            text("UPDATE document_uploads SET status = 'completed' WHERE id = :id"), {"id": upload_id}
        )
        await _start_ingest(s, user_id, up.document_id)
        return to_public(await _get(s, up.document_id))


async def create_text(user_id, title: str, content: str) -> dict:
    data = content.encode("utf-8")
    if not content.strip():
        raise ApiError(422, "empty", "The text is empty")
    async with user_session(user_id) as s:
        doc_id = (
            await s.execute(
                text(
                    "INSERT INTO documents (user_id, title, filename, ext, mime, size_bytes) "
                    "VALUES (:u, :t, :f, 'md', 'text/markdown', :sz) RETURNING id"
                ),
                {"u": user_id, "t": title[:200], "f": "text.md", "sz": len(data)},
            )  # fmt: skip
        ).scalar_one()
        storage().write_all(user_id, doc_id, data)
        await _start_ingest(s, user_id, doc_id)
        return to_public(await _get(s, doc_id))


async def list_documents(user_id) -> list[dict]:
    async with user_session(user_id) as s:
        rows = (
            await s.execute(
                text("SELECT * FROM documents WHERE status <> 'deleting' ORDER BY created_at DESC")
            )
        ).all()
    return [to_public(r) for r in rows]


async def get_document(user_id, doc_id: uuid.UUID) -> dict:
    async with user_session(user_id) as s:
        row = await _get(s, doc_id)
    if row.status == "deleting":
        raise not_found("document")
    return to_public(row)


async def update_document(user_id, doc_id: uuid.UUID, changes: dict) -> dict:
    """title / tutor_enabled / required / level / topics / doc_type. Labels set here always win."""
    async with user_session(user_id) as s:
        row = await _get(s, doc_id)
        if row.status == "deleting":
            raise not_found("document")
        sets, params, payload = [], {"id": doc_id}, {}
        for f in ("title", "tutor_enabled", "required", "level", "doc_type", "topics"):
            if f in changes:
                sets.append(f"{f} = :{f}")
                params[f] = changes[f]
                if f != "title":
                    payload[f] = changes[f] if not (f == "level" and changes[f] is None) else "any"
        labels = {k: changes[k] for k in ("level", "doc_type", "topics") if k in changes}
        if labels:
            sets.append("user_labels = user_labels || CAST(:labels AS jsonb)")
            params["labels"] = json.dumps(labels)
        if sets:
            await s.execute(text(f"UPDATE documents SET {', '.join(sets)} WHERE id = :id"), params)
        if payload and row.current_version is not None:
            await jobs.enqueue(s, "vector_sync", user_id, {"op": "set_payload", "document_id": str(doc_id),
                                                           "payload": payload})  # fmt: skip
        if (
            row.kind == "personal"
            and ({"required", "level", "topics", "title"} & changes.keys())
            and row.status == "ready"
        ):
            from tutor.services import outbox

            await outbox.enqueue(
                s, user_id, "profile.updated", {"language": "en", "reason": "document_updated"}
            )
        return to_public(await _get(s, doc_id))


async def delete_document(user_id, doc_id: uuid.UUID) -> None:
    """Hide immediately (status deleting), then a job removes vectors, file and rows."""
    async with user_session(user_id) as s:
        row = await _get(s, doc_id)
        if row.status == "deleting":
            return
        await s.execute(text("UPDATE documents SET status = 'deleting' WHERE id = :id"), {"id": doc_id})
        await jobs.enqueue(s, "vector_sync", user_id, {"op": "delete_document", "document_id": str(doc_id)})
        await events.notify(s, user_id, "document_status", {"document_id": str(doc_id), "status": "deleted"})


async def retry_document(user_id, doc_id: uuid.UUID) -> dict:
    async with user_session(user_id) as s:
        row = await _get(s, doc_id)
        if row.status != "failed":
            raise ApiError(409, "not_failed", "Only failed documents can be retried")
        if row.error_code in ("unsupported_type", "encrypted", "duplicate", "too_large"):
            raise ApiError(409, "not_retryable", "This file cannot be processed; upload a different file")
        await _start_ingest(s, user_id, doc_id)
        return to_public(await _get(s, doc_id))


async def reprocess_document(user_id, doc_id: uuid.UUID) -> dict:
    """Run the ingest again on a ready document, e.g. after turning on image reading (Vision)."""
    async with user_session(user_id) as s:
        row = await _get(s, doc_id)
        if row.status != "ready":
            raise ApiError(409, "not_ready", "Only ready documents can be processed again")
        await _start_ingest(s, user_id, doc_id)
        return to_public(await _get(s, doc_id))


async def download_info(user_id, doc_id: uuid.UUID) -> tuple[str, str, str]:
    async with user_session(user_id) as s:
        row = await _get(s, doc_id)
    if row.status in ("deleting", "uploading"):
        raise not_found("document")
    return str(storage().path(user_id, doc_id)), row.filename, row.mime or "application/octet-stream"


async def document_metadata(user_id) -> list[dict[str, Any]]:
    async with user_session(user_id) as s:
        rows = (
            await s.execute(text("SELECT id, title, topics, level, required FROM documents WHERE status = 'ready' "
                                 "AND kind = 'personal' AND tutor_enabled ORDER BY required DESC, created_at DESC LIMIT 50"))
        ).all()  # fmt: skip
    return [{"document_id": str(r.id), "title": r.title, "topics": list(r.topics or []), "level": r.level,
             "required": r.required} for r in rows]  # fmt: skip


# --- knowledge context ---------------------------------------------------------

MAX_KNOWLEDGE = 50


async def list_knowledge(user_id, only_enabled: bool = False) -> list[dict]:
    q = (
        "SELECT * FROM knowledge_contexts"
        + (" WHERE enabled" if only_enabled else "")
        + " ORDER BY created_at"
    )
    async with user_session(user_id) as s:
        rows = (await s.execute(text(q))).all()
    return [{"id": str(r.id), "kind": r.kind, "title": r.title, "content": r.content, "enabled": r.enabled,
             "created_at": r.created_at, "updated_at": r.updated_at} for r in rows]  # fmt: skip


async def create_knowledge(user_id, kind: str, title: str, content: str, enabled: bool) -> dict:
    async with user_session(user_id) as s:
        n = (await s.execute(text("SELECT count(*) FROM knowledge_contexts"))).scalar_one()
        if n >= MAX_KNOWLEDGE:
            raise ApiError(409, "too_many", f"At most {MAX_KNOWLEDGE} knowledge entries")
        kid = (
            await s.execute(
                text(
                    "INSERT INTO knowledge_contexts (user_id, kind, title, content, enabled) VALUES (:u, :k, :t, :c, :e) "
                    "RETURNING id"
                ),
                {"u": user_id, "k": kind, "t": title, "c": content, "e": enabled},
            )  # fmt: skip
        ).scalar_one()
    return next(k for k in await list_knowledge(user_id) if k["id"] == str(kid))


async def update_knowledge(user_id, kid: uuid.UUID, changes: dict) -> dict:
    if changes:
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        async with user_session(user_id) as s:
            res = await s.execute(
                text(f"UPDATE knowledge_contexts SET {sets} WHERE id = :id"), changes | {"id": kid}
            )
            if res.rowcount == 0:
                raise not_found("knowledge")
    found = next((k for k in await list_knowledge(user_id) if k["id"] == str(kid)), None)
    if found is None:
        raise not_found("knowledge")
    return found


async def delete_knowledge(user_id, kid: uuid.UUID) -> None:
    async with user_session(user_id) as s:
        res = await s.execute(text("DELETE FROM knowledge_contexts WHERE id = :id"), {"id": kid})
    if res.rowcount == 0:
        raise not_found("knowledge")
