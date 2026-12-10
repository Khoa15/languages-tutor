"""Per-user Vision LLM setting and reading images during ingest.

Default is local (OpenAI-compatible endpoint such as Ollama on the same host: images never leave
the server). Cloud providers are used only when the learner picks one AND ticked the consent box.
If the vision model is off or cannot be reached, the document is still ingested from its text and
the quality panel says how many images were not read."""

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import text

from lt_shared.vision import (
    CLOUD_PROVIDERS,
    VisionClient,
    VisionConfig,
    VisionError,
    VisionUnavailable,
    list_models,
)
from tutor import crypto_box
from tutor.config import get_settings
from tutor.db import user_session
from tutor.errors import ApiError
from tutor.ingest.extract import Extracted
from tutor.services.models import provider_keys
from tutor.services.usage import record_usage

logger = logging.getLogger(__name__)

PROVIDERS = ("local", "openrouter", "openai", "nim")
PROVIDER_LABELS = {"local": "Local (máy chủ của bạn)", "openrouter": "OpenRouter", "openai": "OpenAI",
                   "nim": "NVIDIA NIM"}  # fmt: skip
MODEL_RE = re.compile(r"^[A-Za-z0-9._:/@+\-]{1,120}$")
MAX_DESCRIPTION_CHARS = 6000


def image_label(page: int | None) -> str:
    """How an image passage is cited (kept inside the chunk so every answer can quote it)."""
    return f"[Mô tả ảnh, trang {page}]" if page else "[Mô tả ảnh]"


def local_endpoints() -> list[str]:
    return [e.strip().rstrip("/") for e in get_settings().vision_local_endpoints.split(",") if e.strip()]


def default_model(provider: str) -> str:
    s = get_settings()
    return {"local": s.vision_local_model, "openrouter": s.vision_openrouter_model, "openai": s.vision_openai_model,
            "nim": s.vision_nim_model}.get(provider, "")  # fmt: skip


def _server_key(provider: str) -> str:
    return provider_keys().key_for(provider)


# --- settings (one row per user, RLS) ------------------------------------------------


async def _row(user_id):
    async with user_session(user_id) as s:
        return (
            await s.execute(text("SELECT * FROM user_vision_settings WHERE user_id = :u"), {"u": user_id})
        ).first()


def _defaults() -> dict[str, Any]:
    p = get_settings().vision_default_provider
    return {"enabled": True, "provider": p if p in PROVIDERS else "local", "model": None,
            "local_endpoint": None, "api_key_enc": None, "api_key_hint": None, "cloud_consent_at": None}  # fmt: skip


def _public(user_id, r: dict) -> dict:
    eps = local_endpoints()
    provider = r["provider"]
    return {
        "enabled": r["enabled"],
        "provider": provider,
        "model": r["model"],
        "effective_model": r["model"] or default_model(provider),
        "local_endpoint": r["local_endpoint"] if r["local_endpoint"] in eps else (eps[0] if eps else None),
        "has_api_key": crypto_box.decrypt(user_id, r["api_key_enc"]) is not None,
        "api_key_hint": r["api_key_hint"],
        "cloud_consent": r["cloud_consent_at"] is not None,
        "cloud_consent_at": r["cloud_consent_at"],
        "options": {
            "local_endpoints": eps,
            "providers": [
                {
                    "id": p,
                    "label": PROVIDER_LABELS[p],
                    "cloud": p in CLOUD_PROVIDERS,
                    "default_model": default_model(p),
                    "server_key": bool(_server_key(p)),
                }
                for p in PROVIDERS
            ],
        },  # fmt: skip
    }


async def get_settings_for(user_id) -> dict:
    r = await _row(user_id)
    return _public(user_id, dict(r._mapping) if r else _defaults())


async def save_settings(user_id, body: dict) -> dict:
    """body: enabled, provider, model?, local_endpoint?, api_key? (None keep, "" remove), cloud_consent."""
    provider = body["provider"]
    if provider not in PROVIDERS:
        raise ApiError(422, "bad_provider", "Unknown vision provider")
    model = (body.get("model") or "").strip() or None
    if model and not MODEL_RE.match(model):
        raise ApiError(422, "bad_model", "Model names may only contain letters, digits and . _ : / @ + -")
    endpoint = (body.get("local_endpoint") or "").strip().rstrip("/") or None
    if endpoint and endpoint not in local_endpoints():
        raise ApiError(422, "bad_endpoint", "Choose one of the local endpoints configured on the server")
    cur = await _row(user_id)
    cur_d = dict(cur._mapping) if cur else _defaults()
    key_enc, hint = cur_d["api_key_enc"], cur_d["api_key_hint"]
    new_key = body.get("api_key")
    if new_key is not None:
        new_key = new_key.strip()
        if new_key and (len(new_key) > 400 or not new_key.isprintable()):
            raise ApiError(422, "bad_api_key", "The API key looks invalid")
        key_enc, hint = (
            (crypto_box.encrypt(user_id, new_key), crypto_box.fingerprint(new_key))
            if new_key
            else (None, None)
        )
    consent = bool(body.get("cloud_consent"))
    if provider in CLOUD_PROVIDERS and body.get("enabled", True):
        if not consent:
            raise ApiError(422, "consent_required",
                           "Tick the consent box to send document images to a cloud provider")  # fmt: skip
        if not key_enc and not _server_key(provider):
            raise ApiError(422, "api_key_required", f"Enter your {PROVIDER_LABELS[provider]} API key")
    async with user_session(user_id) as s:
        await s.execute(
            text("INSERT INTO user_vision_settings (user_id, enabled, provider, model, local_endpoint, api_key_enc, "
                 "api_key_hint, cloud_consent_at) VALUES (:u, :e, :p, :m, :le, :k, :h, CASE WHEN :c THEN now() END) "
                 "ON CONFLICT (user_id) DO UPDATE SET enabled = :e, provider = :p, model = :m, local_endpoint = :le, "
                 "api_key_enc = :k, api_key_hint = :h, cloud_consent_at = CASE WHEN :c THEN "
                 "coalesce(user_vision_settings.cloud_consent_at, now()) END"),
            {"u": user_id, "e": bool(body.get("enabled", True)), "p": provider, "m": model, "le": endpoint,
             "k": key_enc, "h": hint, "c": consent},
        )  # fmt: skip
    return await get_settings_for(user_id)


@dataclass
class Resolved:
    config: VisionConfig | None
    status: str  # ok | disabled | no_consent | no_key | not_configured


async def resolve(user_id) -> Resolved:
    """The vision config to use for this user's next ingest (never a cloud one without consent)."""
    r = await _row(user_id)
    d = dict(r._mapping) if r else _defaults()
    s = get_settings()
    if not d["enabled"]:
        return Resolved(None, "disabled")
    provider = d["provider"]
    if s.vision_default_provider == "mock" and r is None:
        return Resolved(VisionConfig("mock", "mock"), "ok")
    model = d["model"] or default_model(provider)
    if provider == "local":
        eps = local_endpoints()
        if not eps:
            return Resolved(None, "not_configured")
        ep = d["local_endpoint"] if d["local_endpoint"] in eps else eps[0]
        return Resolved(VisionConfig("local", model, base_url=ep, timeout=s.vision_timeout_s), "ok")
    if d["cloud_consent_at"] is None:
        return Resolved(None, "no_consent")
    key = crypto_box.decrypt(user_id, d["api_key_enc"]) or _server_key(provider)
    if not key:
        return Resolved(None, "no_key")
    return Resolved(VisionConfig(provider, model, api_key=key, timeout=s.vision_timeout_s,  # type: ignore[arg-type]
                                 openrouter_deny_data_collection=s.openrouter_deny_data_collection), "ok")  # fmt: skip


def client_for(config: VisionConfig) -> VisionClient:
    """Seam for tests (monkeypatched with a fake endpoint)."""
    return VisionClient(config)


async def local_models(user_id, endpoint: str | None) -> dict:
    eps = local_endpoints()
    ep = (endpoint or "").rstrip("/") or (eps[0] if eps else "")
    if ep not in eps:
        raise ApiError(422, "bad_endpoint", "Choose one of the local endpoints configured on the server")
    try:
        return {"endpoint": ep, "available": True, "models": await list_models(ep)}
    except (httpx.HTTPError, ValueError):
        return {"endpoint": ep, "available": False, "models": []}


def _probe_image() -> bytes:
    """A small chart-like picture with a word on it, to test the configured model end to end."""
    import io

    from PIL import Image, ImageDraw

    img = Image.new("RGB", (320, 200), "white")
    d = ImageDraw.Draw(img)
    for i, h in enumerate((60, 120, 90)):
        d.rectangle([40 + i * 90, 170 - h, 100 + i * 90, 170], fill=(79, 70, 229))
    d.text((40, 10), "SALES 2026", fill="black")
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


async def check_settings(user_id) -> dict:
    res = await resolve(user_id)
    if res.config is None:
        return {"ok": False, "status": res.status}
    t0 = time.perf_counter()
    try:
        out = await client_for(res.config).describe(_probe_image(), max_tokens=200)
    except VisionUnavailable:
        return {"ok": False, "status": "unavailable"}
    except VisionError:
        return {"ok": False, "status": "error"}
    await record_usage(
        user_id, "vision", res.config.provider, res.config.model, out.input_tokens, out.output_tokens
    )
    return {"ok": True, "status": "ok", "latency_ms": int((time.perf_counter() - t0) * 1000),
            "sample": out.text[:300]}  # fmt: skip


# --- ingest: describe every kept image --------------------------------------------------


async def describe_images(user_id, ex: Extracted, cache: dict[str, str] | None, *, allow_calls: bool = True,
                          on_progress=None) -> dict[str, Any]:  # fmt: skip
    """Fill image elements with "[Mô tả ảnh, trang X]\\n<description>" and drop the ones not read.

    `cache` maps image sha -> description (job checkpoint), so a retried job neither pays twice nor
    produces different chunks. Returns stats for the quality panel."""
    cache = cache if cache is not None else {}
    img_elems = [e for e in ex.elements if e.kind == "image" and e.image is not None]
    st = ex.image_stats
    stats: dict[str, Any] = {
        "images_found": st.get("found", 0), "images_kept": len(ex.images),
        "images_small": st.get("small", 0) + st.get("blank", 0), "images_duplicate": st.get("duplicate", 0),
        "images_over_limit": st.get("over_limit", 0), "images_unreadable": st.get("unreadable", 0),
        "images_described": 0, "images_failed": 0, "images_not_read": 0, "vision_status": "none",
        "vision_provider": None, "vision_model": None,
    }  # fmt: skip
    if not img_elems:
        return stats
    res = await resolve(user_id) if allow_calls else Resolved(None, "cached")
    if res.config is not None:
        stats["vision_provider"], stats["vision_model"] = res.config.provider, res.config.model
    s = get_settings()
    deadline = time.monotonic() + s.vision_doc_budget_s
    stop_reason: str | None = None if res.config else res.status
    sem = asyncio.Semaphore(max(1, s.vision_concurrency))
    results: dict[int, str | None] = {}
    failed: set[int] = set()
    done = 0

    async def one(idx: int) -> None:
        nonlocal stop_reason, done
        ref = ex.images[idx]
        if ref.sha in cache:
            results[idx] = cache[ref.sha]
            return
        async with sem:
            if stop_reason or res.config is None:
                return
            if time.monotonic() > deadline:
                stop_reason = "timeout"
                return
            try:
                out = await client_for(res.config).describe(ref.data, ref.mime)
            except VisionUnavailable as exc:
                logger.warning("vision_unavailable", extra={"extra_fields": {"provider": res.config.provider,
                                                                             "reason": str(exc)}})  # fmt: skip
                stop_reason = "unavailable"
                return
            except VisionError as exc:
                logger.info("vision_image_failed", extra={"extra_fields": {"reason": str(exc)}})
                failed.add(idx)
                return
            await record_usage(user_id, "vision", res.config.provider, res.config.model, out.input_tokens,
                               out.output_tokens)  # fmt: skip
            desc = re.sub(r"\n{3,}", "\n\n", out.text).strip()[:MAX_DESCRIPTION_CHARS]
            cache[ref.sha] = desc
            results[idx] = desc
            done += 1
            if on_progress:
                await on_progress(done, len(img_elems))

    await asyncio.gather(*(one(e.image) for e in img_elems))  # type: ignore[arg-type]
    kept = []
    for e in ex.elements:
        if e.kind != "image" or e.image is None:
            kept.append(e)
            continue
        desc = results.get(e.image)
        if desc:
            e.text = f"{image_label(e.page)}\n{desc}"
            kept.append(e)
    ex.elements = kept
    stats["images_described"] = sum(1 for v in results.values() if v)
    stats["images_failed"] = len(failed)
    stats["images_not_read"] = len(img_elems) - stats["images_described"] - stats["images_failed"]
    if stats["images_not_read"]:
        stats["vision_status"] = stop_reason or "unavailable"
    elif stats["images_failed"]:
        stats["vision_status"] = "partial"
    else:
        stats["vision_status"] = "ok"
    return stats
