"""Job handlers: ingest, vector_sync, cleanup, reconcile."""

import logging

from sqlalchemy import text

from lt_shared.logging import security_event
from tutor.db import system_session, user_session
from tutor.ingest import pipeline
from tutor.ingest.extract import IngestError
from tutor.jobs import PermanentError, enqueue, handler
from tutor.repositories.vectors import repo as vector_repo
from tutor.storage import storage

logger = logging.getLogger(__name__)


async def _ingest_failed(payload: dict, owner: str | None, exc: PermanentError) -> None:
    await pipeline.mark_failed(owner, payload["document_id"], exc.code, exc.message)


@handler("ingest", on_failure=_ingest_failed)
async def ingest(payload, owner, checkpoint, save_checkpoint):
    try:
        await pipeline.run(payload, owner, checkpoint, save_checkpoint)
    except IngestError as exc:
        raise PermanentError(exc.code, exc.message) from exc


@handler("vector_sync")
async def vector_sync(payload, owner, checkpoint, save_checkpoint):
    """Postgres is written first; Qdrant follows. Every operation is idempotent."""
    op, r = payload["op"], vector_repo()
    await r.ensure_collection()
    if op == "set_payload":
        await r.set_payload(owner, payload["document_id"], payload["payload"])
    elif op == "delete_document":
        await r.delete_document(owner, payload["document_id"])
        async with user_session(owner) as s:
            await s.execute(
                text("DELETE FROM documents WHERE id = :id AND status = 'deleting'"),
                {"id": payload["document_id"]},
            )
        storage().delete(owner, payload["document_id"])
    elif op == "delete_tenant":
        await r.delete_tenant(owner)
        storage().delete_user(owner)


@handler("cleanup")
async def cleanup(payload, owner, checkpoint, save_checkpoint):
    async with system_session() as s:
        expired = (await s.execute(text("SELECT * FROM cleanup_expired_uploads()"))).all()
        traces = (await s.execute(text("SELECT cleanup_old_traces(30)"))).scalar_one()
    for row in expired:
        storage().delete(row.user_id, row.document_id)
    logger.info(
        "cleanup_done", extra={"extra_fields": {"expired_uploads": len(expired), "old_traces": traces}}
    )


@handler("reconcile")
async def reconcile(payload, owner, checkpoint, save_checkpoint):
    """Nightly: Postgres chunk count must equal Qdrant point count, otherwise re-ingest."""
    r = vector_repo()
    await r.ensure_collection()
    async with system_session() as s:
        docs = (await s.execute(text("SELECT * FROM ready_documents_for_reconcile()"))).all()
    fixed = 0
    for d in docs:
        async with user_session(d.user_id) as s:
            doc = (await s.execute(text("SELECT current_version, chunk_count, ingest_version FROM documents WHERE id = :id"),
                                   {"id": d.document_id})).first()  # fmt: skip
        if doc is None or doc.current_version is None:
            continue
        points = await r.count(d.user_id, d.document_id, doc.current_version)
        if points != doc.chunk_count:
            security_event(
                "reconcile_mismatch", document_id=str(d.document_id), points=points, chunks=doc.chunk_count
            )
            async with user_session(d.user_id) as s:
                v = doc.ingest_version + 1
                await s.execute(
                    text("UPDATE documents SET ingest_version = :v WHERE id = :id"),
                    {"v": v, "id": d.document_id},
                )
                await enqueue(
                    s, "ingest", d.user_id, {"document_id": str(d.document_id), "ingest_version": v}
                )
            fixed += 1
    logger.info("reconcile_done", extra={"extra_fields": {"documents": len(docs), "reingest": fixed}})


@handler("doc_eval")
async def doc_eval(payload, owner, checkpoint, save_checkpoint):
    from tutor.services import quality

    await quality.evaluate_document(owner, payload["document_id"], int(payload["ingest_version"]))


@handler("answer_eval")
async def answer_eval(payload, owner, checkpoint, save_checkpoint):
    from tutor.services import quality

    await quality.evaluate_answer(owner, payload["message_id"])
