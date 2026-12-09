"""HTTP client for planner-api. Reads: 5 s timeout + retry with backoff. Writes only go through the
outbox dispatcher (with Idempotency-Key = event_id)."""

import asyncio
import uuid
from typing import Any

import httpx

from lt_shared.internal_api import IDEMPOTENCY_HEADER, SERVICE_TOKEN_HEADER
from tutor.config import get_settings


class PlannerUnavailable(Exception):
    pass


class PlannerNotFound(Exception):
    pass


_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        s = get_settings()
        _client = httpx.AsyncClient(base_url=f"{s.planner_url}/internal/v1", timeout=5.0,
                                    headers={SERVICE_TOKEN_HEADER: s.planner_service_token})  # fmt: skip
    return _client


def set_client(c: httpx.AsyncClient | None) -> None:
    """Tests inject an ASGI client pointing at an in-process planner app."""
    global _client
    _client = c


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None


async def get(path: str, params: dict | None = None, retries: int = 2) -> Any:
    for attempt in range(retries + 1):
        try:
            r = await client().get(path, params=params)
            if r.status_code == 404:
                raise PlannerNotFound(path)
            r.raise_for_status()
            return r.json()
        except PlannerNotFound:
            raise
        except (httpx.HTTPError, httpx.HTTPStatusError) as exc:
            if attempt == retries:
                raise PlannerUnavailable(str(exc)) from exc
            await asyncio.sleep(0.2 * 2**attempt)
    raise PlannerUnavailable(path)


async def write(method: str, path: str, body: Any | None, idempotency_key: uuid.UUID | str) -> Any:
    r = await client().request(method, path, json=body, headers={IDEMPOTENCY_HEADER: str(idempotency_key)})
    if r.status_code >= 400:
        raise httpx.HTTPStatusError(
            f"planner {method} {path} -> {r.status_code}", request=r.request, response=r
        )
    return r.json() if r.content else None
