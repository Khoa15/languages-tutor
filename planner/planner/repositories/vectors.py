"""The only module of planner-api allowed to import qdrant_client.

planner_curriculum holds the self-written CEFR framework only: no user data."""

import uuid

from qdrant_client import AsyncQdrantClient, models

from planner.config import get_settings

COLLECTION = "planner_curriculum"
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


class CurriculumRepository:
    def __init__(self, dim: int, collection: str = COLLECTION):
        self.dim, self.collection = dim, collection

    async def ensure_collection(self) -> None:
        c = client()
        if not await c.collection_exists(self.collection):
            await c.create_collection(
                self.collection,
                vectors_config=models.VectorParams(size=self.dim, distance=models.Distance.COSINE),
            )
            await c.create_payload_index(self.collection, "level", models.PayloadSchemaType.KEYWORD)
            await c.create_payload_index(self.collection, "language", models.PayloadSchemaType.KEYWORD)

    async def upsert(self, points: list[tuple[uuid.UUID, list[float], dict]]) -> None:
        await client().upsert(
            self.collection,
            points=[
                models.PointStruct(id=str(pid), vector=vec, payload=payload) for pid, vec, payload in points
            ],
            wait=True,
        )

    async def search(
        self, vector: list[float], language: str, levels: list[str] | None, top_k: int = 6
    ) -> list[str]:
        must = [models.FieldCondition(key="language", match=models.MatchValue(value=language))]
        if levels:
            must.append(models.FieldCondition(key="level", match=models.MatchAny(any=levels)))
        res = await client().query_points(self.collection, query=vector, query_filter=models.Filter(must=must),
                                          limit=min(top_k, 20), with_payload=False)  # fmt: skip
        return [str(p.id) for p in res.points]
