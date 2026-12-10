import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from tutor.api.deps import CurrentUser, current_user, verify_csrf
from tutor.errors import ApiError
from tutor.ratelimit import limiter
from tutor.services import documents as svc

router = APIRouter(tags=["documents"], dependencies=[Depends(verify_csrf)])
Level = Literal["A1", "A2", "B1", "B2", "C1", "C2"]


class UploadCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)
    title: str | None = Field(default=None, max_length=200)


class TextCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=svc.MAX_TEXT_CHARS)


class DocumentPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    tutor_enabled: bool | None = None
    required: bool | None = None
    level: Level | None = None
    doc_type: str | None = Field(default=None, max_length=30)
    topics: list[str] | None = Field(default=None, max_length=10)


class KnowledgeCreate(BaseModel):
    kind: Literal["style", "role", "rule"]
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=2000)
    enabled: bool = True


class KnowledgePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    enabled: bool | None = None


def _limit(user: CurrentUser, key: str, n: int, per_s: int) -> None:
    limiter.check(f"{key}:{user.id}", n, per_s)


@router.post("/me/documents/uploads", status_code=201)
async def create_upload(body: UploadCreate, user: CurrentUser = Depends(current_user)) -> dict:
    _limit(user, "upload_create", 30, 3600)
    return await svc.create_upload(user.id, body.filename, body.size, body.title)


@router.get("/me/documents/uploads/{upload_id}")
async def get_upload(upload_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await svc.get_upload(user.id, upload_id)


@router.put("/me/documents/uploads/{upload_id}/parts/{n}")
async def put_part(
    upload_id: uuid.UUID, n: int, request: Request, user: CurrentUser = Depends(current_user)
) -> dict:
    declared = int(request.headers.get("content-length") or 0)
    if declared > svc.PART_SIZE:
        raise ApiError(413, "part_too_large", "Each part is at most 8 MB")
    data = bytearray()
    async for piece in request.stream():
        data.extend(piece)
        if len(data) > svc.PART_SIZE:
            raise ApiError(413, "part_too_large", "Each part is at most 8 MB")
    return await svc.put_part(user.id, upload_id, n, bytes(data))


@router.post("/me/documents/uploads/{upload_id}/complete", status_code=202)
async def complete_upload(upload_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await svc.complete_upload(user.id, upload_id)


@router.post("/me/documents/text", status_code=202)
async def create_text(body: TextCreate, user: CurrentUser = Depends(current_user)) -> dict:
    _limit(user, "upload_create", 30, 3600)
    return await svc.create_text(user.id, body.title, body.content)


@router.get("/me/documents")
async def list_documents(user: CurrentUser = Depends(current_user)) -> dict:
    return {"documents": await svc.list_documents(user.id)}


@router.get("/me/documents/quality")
async def documents_quality(user: CurrentUser = Depends(current_user)) -> dict:
    """How well the Tutor works with *your* documents: self-tests, answer scores, warnings, usage."""
    from tutor.services import quality

    return await quality.summary(user.id)


@router.post("/me/documents/{doc_id}/evaluate", status_code=202)
async def evaluate_document(doc_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    from tutor.services import quality

    _limit(user, "doc_eval", 10, 3600)
    await quality.request_document_eval(user.id, doc_id)
    return {"queued": True}


@router.get("/me/documents/{doc_id}")
async def get_document(doc_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await svc.get_document(user.id, doc_id)


@router.patch("/me/documents/{doc_id}")
async def patch_document(
    doc_id: uuid.UUID, body: DocumentPatch, user: CurrentUser = Depends(current_user)
) -> dict:
    changes = body.model_dump(exclude_unset=True)
    if "topics" in changes and changes["topics"] is not None:
        changes["topics"] = [t.strip().lower()[:40] for t in changes["topics"] if t.strip()]
    for f in ("title", "tutor_enabled", "required", "topics"):
        if f in changes and changes[f] is None:
            raise ApiError(422, "invalid", f"{f} cannot be null")
    return await svc.update_document(user.id, doc_id, changes)


@router.delete("/me/documents/{doc_id}", status_code=204)
async def delete_document(doc_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> Response:
    await svc.delete_document(user.id, doc_id)
    return Response(status_code=204)


@router.post("/me/documents/{doc_id}/retry", status_code=202)
async def retry_document(doc_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    return await svc.retry_document(user.id, doc_id)


@router.post("/me/documents/{doc_id}/reprocess", status_code=202)
async def reprocess_document(doc_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> dict:
    _limit(user, "reprocess", 20, 3600)
    return await svc.reprocess_document(user.id, doc_id)


@router.get("/me/documents/{doc_id}/download")
async def download(doc_id: uuid.UUID, user: CurrentUser = Depends(current_user)) -> FileResponse:
    path, filename, mime = await svc.download_info(user.id, doc_id)
    # Always an attachment (never rendered inline on our origin), nosniff, sandboxed.
    return FileResponse(path, media_type=mime, filename=filename, content_disposition_type="attachment",
                        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"})  # fmt: skip


@router.get("/me/knowledge")
async def list_knowledge(user: CurrentUser = Depends(current_user)) -> dict:
    return {"knowledge": await svc.list_knowledge(user.id)}


@router.post("/me/knowledge", status_code=201)
async def create_knowledge(body: KnowledgeCreate, user: CurrentUser = Depends(current_user)) -> dict:
    return await svc.create_knowledge(user.id, body.kind, body.title, body.content, body.enabled)


@router.patch("/me/knowledge/{kid}")
async def patch_knowledge(
    kid: uuid.UUID, body: KnowledgePatch, user: CurrentUser = Depends(current_user)
) -> dict:
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    return await svc.update_knowledge(user.id, kid, changes)


@router.delete("/me/knowledge/{kid}", status_code=204)
async def delete_knowledge(kid: uuid.UUID, user: CurrentUser = Depends(current_user)) -> Response:
    await svc.delete_knowledge(user.id, kid)
    return Response(status_code=204)
