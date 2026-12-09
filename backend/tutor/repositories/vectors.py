"""The ONLY module of tutor-api allowed to import qdrant_client (enforced by ruff TID251).

Every operation takes the owner's user_id and adds `tenant_id = user:<id>` to the filter, so a
query can never return another user's points. Payloads hold no text content."""

import uuid
from dataclasses import dataclass

from qdrant_client import AsyncQdrantClient, models

from tutor.config import get_settings

COLLECTION = "tutor_chunks"
_client: AsyncQdrantClient | None = None


def client() -> AsyncQdrantClient:
    global _client
    if _client is None:
        s = get_settings()
        _client = AsyncQdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key or None, timeout=30,
                                    https=s.qdrant_url.startswith("https"))  # fmt: skip
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.close()
    _client = None


def tenant(user_id: uuid.UUID | str) -> str:
    return f"user:{user_id}"


@dataclass
class Hit:
    chunk_id: str
    score: float
    payload: dict


class ChunkRepository:
    def __init__(self, dim: int, collection: str = COLLECTION):
        self.dim, self.collection = dim, collection

    async def ensure_collection(self) -> None:
        c = client()
        if await c.collection_exists(self.collection):
            return
        # Multitenancy by payload: per-tenant HNSW graphs (m=0 globally, payload_m=16).
        await c.create_collection(
            self.collection,
            vectors_config=models.VectorParams(size=self.dim, distance=models.Distance.COSINE),
            hnsw_config=models.HnswConfigDiff(m=0, payload_m=16),
        )
        await c.create_payload_index(
            self.collection, "tenant_id",
            models.KeywordIndexParams(type=models.KeywordIndexType.KEYWORD, is_tenant=True),
        )  # fmt: skip
        for field in ("document_id", "language", "level", "topics", "doc_type"):
            await c.create_payload_index(self.collection, field, models.PayloadSchemaType.KEYWORD)
        for field in ("tutor_enabled", "required", "active"):
            await c.create_payload_index(self.collection, field, models.PayloadSchemaType.BOOL)
        await c.create_payload_index(self.collection, "ingest_version", models.PayloadSchemaType.INTEGER)

    def _tenant_filter(self, user_id, *extra: models.Condition) -> models.Filter:
        return models.Filter(must=[models.FieldCondition(key="tenant_id", match=models.MatchValue(value=tenant(user_id))),
                                   *extra])  # fmt: skip

    async def upsert(self, user_id, points: list[tuple[str, list[float], dict]]) -> None:
        t = tenant(user_id)
        await client().upsert(
            self.collection,
            points=[
                models.PointStruct(id=pid, vector=vec, payload={**payload, "tenant_id": t})
                for pid, vec, payload in points
            ],
            wait=True,
        )

    async def search(self, user_id, vector: list[float], *, language: str | None, levels: list[str] | None,
                     top_k: int) -> list[Hit]:  # fmt: skip
        conds: list[models.Condition] = [
            models.FieldCondition(key="tutor_enabled", match=models.MatchValue(value=True)),
            models.FieldCondition(key="active", match=models.MatchValue(value=True)),
        ]
        if language:
            conds.append(models.FieldCondition(key="language", match=models.MatchAny(any=[language, "any"])))
        if levels:
            conds.append(models.FieldCondition(key="level", match=models.MatchAny(any=[*levels, "any"])))
        flt = self._tenant_filter(user_id, *conds)
        res = await client().query_points(
            self.collection, query=vector, query_filter=flt, limit=top_k, with_payload=True
        )
        return [Hit(str(p.id), p.score, p.payload or {}) for p in res.points]

    async def set_payload(
        self, user_id, document_id, payload: dict, ingest_version: int | None = None
    ) -> None:
        conds = [models.FieldCondition(key="document_id", match=models.MatchValue(value=str(document_id)))]
        if ingest_version is not None:
            conds.append(
                models.FieldCondition(key="ingest_version", match=models.MatchValue(value=ingest_version))
            )
        await client().set_payload(
            self.collection, payload=payload, points=self._tenant_filter(user_id, *conds), wait=True
        )

    async def count(self, user_id, document_id, ingest_version: int) -> int:
        res = await client().count(
            self.collection,
            count_filter=self._tenant_filter(
                user_id,
                models.FieldCondition(key="document_id", match=models.MatchValue(value=str(document_id))),
                models.FieldCondition(key="ingest_version", match=models.MatchValue(value=ingest_version)),
            ),
            exact=True,
        )
        return res.count

    async def delete_document(self, user_id, document_id, except_version: int | None = None) -> None:
        flt = self._tenant_filter(
            user_id, models.FieldCondition(key="document_id", match=models.MatchValue(value=str(document_id)))
        )
        if except_version is not None:
            flt.must_not = [
                models.FieldCondition(key="ingest_version", match=models.MatchValue(value=except_version))
            ]
        await client().delete(self.collection, points_selector=models.FilterSelector(filter=flt), wait=True)

    async def delete_tenant(self, user_id) -> None:
        await client().delete(self.collection, points_selector=models.FilterSelector(filter=self._tenant_filter(user_id)),
                              wait=True)  # fmt: skip


def repo() -> ChunkRepository:
    return ChunkRepository(get_settings().embedding_dim)
