"""Images in documents read by a Vision LLM: extraction filters, local-by-default per-user setting,
cloud only with consent, encrypted keys, ingest that survives a missing vision model, citations."""

import io
import json

import httpx
import pytest
from PIL import Image, ImageDraw

from lt_shared.vision import VisionClient, VisionConfig, VisionError, VisionResult, VisionUnavailable
from tests.test_documents import ingest_all, upload_file
from tutor import crypto_box
from tutor.ingest import extract as ex
from tutor.services import quality as quality_svc
from tutor.services import rag, vision

TEXT_P1 = ("Quarterly report for the sales team. The chart below compares revenue for the first three "
           "quarters of the year across all regions.")  # fmt: skip


def chart(w=480, h=320, seed=0) -> Image.Image:
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    for i, bar in enumerate((80, 160, 120)):
        d.rectangle([60 + i * 120, h - 30 - bar - seed, 140 + i * 120, h - 30], fill=(79, 70, 229))
    d.text((60, 10), f"Revenue by quarter {seed}", fill="black")
    return img


def jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def make_pdf(pages: list[dict]) -> bytes:
    """Minimal valid PDF. Each page: {"text": str | None, "images": [(jpeg bytes, w, h)]}."""
    objs: list[bytes] = []

    def add(b: bytes) -> int:
        objs.append(b)
        return len(objs)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids = []
    pages_id_placeholder = len(objs) + 1
    add(b"")  # Pages, filled below
    for p in pages:
        xobjs, draw = [], []
        if p.get("text"):
            safe = p["text"].replace("(", "").replace(")", "")
            lines = [safe[i : i + 80] for i in range(0, len(safe), 80)]
            body = " ".join(f"({ln}) Tj T*" for ln in lines)
            draw.append(f"BT /F1 11 Tf 14 TL 50 780 Td {body} ET")
        for k, (data, w, h) in enumerate(p.get("images", [])):
            iid = add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                      b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n" % (w, h, len(data))
                      + data + b"\nendstream")  # fmt: skip
            xobjs.append(f"/Im{k} {iid} 0 R")
            draw.append(f"q {w // 2} 0 0 {h // 2} 50 {600 - k * 180} cm /Im{k} Do Q")
        stream = "\n".join(draw).encode()
        cid = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        res = f"<< /Font << /F1 {font} 0 R >> /XObject << {' '.join(xobjs)} >> >>".encode()
        page_ids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] /Resources " % pages_id_placeholder
                            + res + b" /Contents %d 0 R >>" % cid))  # fmt: skip
    kids = " ".join(f"{i} 0 R" for i in page_ids)
    objs[pages_id_placeholder - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id_placeholder)
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(
        b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
    )
    return out.getvalue()


def report_pdf() -> bytes:
    big = jpeg(chart())
    icon = jpeg(chart(60, 60))
    scan = jpeg(chart(500, 700, seed=7))
    return make_pdf([
        {"text": TEXT_P1, "images": [(big, 480, 320), (big, 480, 320), (icon, 60, 60)]},  # chart, duplicate, icon
        {"text": None, "images": [(scan, 500, 700)]},  # scanned page: rendered whole
    ])  # fmt: skip


def report_docx() -> bytes:
    import docx

    d = docx.Document()
    d.add_heading("Sales review", 1)
    d.add_paragraph("Revenue grew in every region this year.")
    for img in (chart(), chart(), chart(40, 40)):  # chart, duplicate, logo
        b = io.BytesIO()
        img.save(b, "PNG")
        b.seek(0)
        d.add_picture(b)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


class FakeVision:
    """Stands in for a local Ollama / cloud model."""

    calls: list[VisionConfig] = []

    def __init__(self, config: VisionConfig):
        self.config = config

    async def describe(
        self, image: bytes, mime: str = "image/jpeg", *, max_tokens: int = 1200
    ) -> VisionResult:
        FakeVision.calls.append(self.config)
        w, h = Image.open(io.BytesIO(image)).size
        kind = "scanned page" if h > w else "bar chart"
        return VisionResult(
            f"A {kind} titled Revenue by quarter: Q1 80, Q2 160, Q3 120 (zephyrium units).", 50, 20
        )


@pytest.fixture
def fake_vision(monkeypatch):
    FakeVision.calls = []
    monkeypatch.setattr(vision, "client_for", lambda cfg: FakeVision(cfg))
    return FakeVision


# --- extraction -------------------------------------------------------------------------


def test_pdf_images_filtered_and_scanned_page_rendered(tmp_path):
    p = tmp_path / "r.pdf"
    p.write_bytes(report_pdf())
    out = ex.extract(str(p), "pdf")
    imgs = [e for e in out.elements if e.kind == "image"]
    assert [(e.page, out.images[e.image].source) for e in imgs] == [(1, "embedded"), (2, "page")]
    assert out.image_stats["small"] == 1 and out.image_stats["duplicate"] == 1
    assert all(max(i.width, i.height) <= ex.MAX_IMAGE_SIDE for i in out.images)


def test_docx_images_in_order_with_section(tmp_path):
    p = tmp_path / "r.docx"
    p.write_bytes(report_docx())
    out = ex.extract(str(p), "docx")
    kinds = [e.kind for e in out.elements]
    assert kinds == ["heading", "paragraph", "image"]
    assert out.elements[-1].section == "Sales review"
    assert out.image_stats == {"found": 3, "small": 1, "duplicate": 1, "over_limit": 0, "unreadable": 0}


def test_image_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "MAX_IMAGES", 1)
    out = ex.Extracted()
    col = ex._ImageCollector(out)
    for seed in range(3):
        col.add(chart(seed=seed * 5), 1, None, "embedded")
    assert len(out.images) == 1 and out.image_stats["over_limit"] == 2


# --- gateway client -----------------------------------------------------------------------


async def test_vision_client_openai_compatible_request():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = (
            str(req.url),
            req.headers.get("authorization"),
            json.loads(req.content),
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": " A chart. "}}],
                                         "usage": {"prompt_tokens": 7, "completion_tokens": 3}})  # fmt: skip

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        cfg = VisionConfig("openrouter", "qwen/qwen2.5-vl-72b-instruct", api_key="sk-or-123")
        r = await VisionClient(cfg, c).describe(b"\xff\xd8jpeg")
    assert r.text == "A chart." and (r.input_tokens, r.output_tokens) == (7, 3)
    assert (
        seen["url"] == "https://openrouter.ai/api/v1/chat/completions" and seen["auth"] == "Bearer sk-or-123"
    )
    assert seen["body"]["provider"] == {"data_collection": "deny"}
    part = seen["body"]["messages"][1]["content"][1]
    assert part["type"] == "image_url" and part["image_url"]["url"].startswith("data:image/jpeg;base64,")

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}]}))) as c:  # fmt: skip
        await VisionClient(
            VisionConfig("local", "qwen2.5vl:7b", base_url="http://ollama:11434/v1"), c
        ).describe(b"x")


@pytest.mark.parametrize(
    "status,exc", [(404, VisionUnavailable), (401, VisionUnavailable), (500, VisionError)]
)
async def test_vision_client_errors(status, exc):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(status))) as c:
        with pytest.raises(exc):
            await VisionClient(VisionConfig("local", "m", base_url="http://x/v1"), c).describe(b"x")


async def test_cloud_without_key_is_unavailable():
    with pytest.raises(VisionUnavailable):
        await VisionClient(VisionConfig("openai", "gpt-4.1-mini")).describe(b"x")


# --- settings ---------------------------------------------------------------------------


async def test_default_is_local_and_cloud_needs_consent_and_key(make_user, owner_sql):
    u = await make_user()
    r = (await u.get("/api/v1/me/vision-settings")).json()
    assert r["enabled"] and r["provider"] == "local" and r["effective_model"] == "qwen2.5vl:7b"
    assert r["local_endpoint"] == "http://127.0.0.1:9/v1" and not r["cloud_consent"]

    base = {"enabled": True, "provider": "openai", "model": "gpt-4.1-mini"}
    r = await u.put("/api/v1/me/vision-settings", json=base)
    assert r.status_code == 422 and r.json()["error"]["code"] == "consent_required"
    r = await u.put("/api/v1/me/vision-settings", json=base | {"cloud_consent": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "api_key_required"
    r = await u.put(
        "/api/v1/me/vision-settings", json=base | {"cloud_consent": True, "api_key": "sk-test-abcdef123456"}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["has_api_key"] and body["api_key_hint"] == "…3456" and "sk-test" not in json.dumps(body)
    stored = owner_sql("SELECT api_key_enc FROM user_vision_settings WHERE user_id = %(u)s", {"u": u.id})[0][
        0
    ]
    assert b"sk-test" not in bytes(stored)
    assert crypto_box.decrypt(u.id, bytes(stored)) == "sk-test-abcdef123456"
    other = await make_user()
    assert crypto_box.decrypt(other.id, bytes(stored)) is None  # bound to its owner

    res = await vision.resolve(u.id)
    assert res.config.provider == "openai" and res.config.api_key == "sk-test-abcdef123456"
    # Saving again without api_key keeps it; switching back to local keeps nothing cloud-bound in use.
    r = await u.put("/api/v1/me/vision-settings", json={"provider": "local", "model": "llama3.2-vision"})
    assert r.json()["has_api_key"] and not r.json()["cloud_consent"]
    res = await vision.resolve(u.id)
    assert res.config.provider == "local" and res.config.model == "llama3.2-vision" and not res.config.api_key

    # The other user still has the default, and cannot see this row (RLS).
    assert (await other.get("/api/v1/me/vision-settings")).json()["provider"] == "local"


async def test_endpoint_must_be_allowlisted_and_model_validated(make_user):
    u = await make_user()
    r = await u.put(
        "/api/v1/me/vision-settings", json={"provider": "local", "local_endpoint": "http://qdrant:6333"}
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_endpoint"
    r = await u.get(
        "/api/v1/me/vision-settings/local-models", params={"endpoint": "http://169.254.169.254/v1"}
    )
    assert r.status_code == 422
    r = await u.put("/api/v1/me/vision-settings", json={"provider": "local", "model": "x; rm -rf /"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_model"
    r = await u.put(
        "/api/v1/me/vision-settings", json={"provider": "local", "local_endpoint": "http://127.0.0.1:10/v1"}
    )
    assert r.status_code == 200 and r.json()["local_endpoint"] == "http://127.0.0.1:10/v1"
    r = (await u.get("/api/v1/me/vision-settings/local-models")).json()
    assert r == {"endpoint": "http://127.0.0.1:9/v1", "available": False, "models": []}
    r = (await u.post("/api/v1/me/vision-settings/test")).json()
    assert r == {"ok": False, "status": "unavailable"}


# --- ingest -----------------------------------------------------------------------------


async def _chunks(owner_sql, doc_id) -> str:
    rows = owner_sql(
        "SELECT content FROM document_chunks WHERE document_id = %(d)s ORDER BY seq", {"d": doc_id}
    )
    return "\n".join(r[0] for r in rows)


async def _quality(u, doc_id) -> dict:
    q = (await u.get("/api/v1/me/documents/quality")).json()
    return next(d for d in q["documents"] if d["document_id"] == doc_id)


async def test_pdf_images_described_and_cited(make_user, owner_sql, fake_vision):
    u = await make_user()
    doc_id = await upload_file(u, "report.pdf", report_pdf())
    await ingest_all()
    d = (await u.get(f"/api/v1/me/documents/{doc_id}")).json()
    assert d["status"] == "ready", d
    content = await _chunks(owner_sql, doc_id)
    assert (
        "[Mô tả ảnh, trang 1]\nA bar chart" in content and "[Mô tả ảnh, trang 2]\nA scanned page" in content
    )
    assert len(fake_vision.calls) == 2 and fake_vision.calls[0].provider == "local"  # default: local
    hits = await rag.search(u.id, "zephyrium units revenue chart", level=None, topics=None, interests=None)
    assert hits and "[Mô tả ảnh, trang" in hits[0]["content"]
    q = await _quality(u, doc_id)
    assert q["stats"]["images_described"] == 2 and q["stats"]["images_small"] == 1
    assert q["stats"]["images_duplicate"] == 1 and q["stats"]["vision_status"] == "ok"
    assert not {"images_not_read", "images_failed", "empty_pages"} & set(q["warnings"])
    usage = owner_sql(
        "SELECT count(*) FROM model_usage WHERE user_id = %(u)s AND kind = 'vision'", {"u": u.id}
    )
    assert usage[0][0] == 2


async def test_docx_image_described(make_user, owner_sql, fake_vision):
    u = await make_user()
    doc_id = await upload_file(u, "review.docx", report_docx())
    await ingest_all()
    assert (await u.get(f"/api/v1/me/documents/{doc_id}")).json()["status"] == "ready"
    assert "[Mô tả ảnh]\nA bar chart" in await _chunks(owner_sql, doc_id)


async def test_local_model_down_still_ingests_text_then_reprocess(make_user, owner_sql, monkeypatch):
    u = await make_user()
    doc_id = await upload_file(u, "report.pdf", report_pdf())
    await ingest_all()  # nothing listens on the local endpoint
    d = (await u.get(f"/api/v1/me/documents/{doc_id}")).json()
    assert d["status"] == "ready", d
    content = await _chunks(owner_sql, doc_id)
    assert "Quarterly report" in content and "Mô tả ảnh" not in content
    q = await _quality(u, doc_id)
    assert "images_not_read" in q["warnings"] and q["stats"]["images_not_read"] == 2
    assert q["stats"]["vision_status"] == "unavailable"

    FakeVision.calls = []
    monkeypatch.setattr(vision, "client_for", lambda cfg: FakeVision(cfg))
    r = await u.post(f"/api/v1/me/documents/{doc_id}/reprocess")
    assert r.status_code == 202, r.text
    await ingest_all()
    assert (await u.get(f"/api/v1/me/documents/{doc_id}")).json()["status"] == "ready"
    assert "[Mô tả ảnh, trang 2]" in await _chunks(owner_sql, doc_id)
    assert "images_not_read" not in (await _quality(u, doc_id))["warnings"]


async def test_scanned_only_pdf_fails_helpfully_then_retry(make_user, monkeypatch):
    u = await make_user()
    scan = make_pdf([{"text": None, "images": [(jpeg(chart(500, 700, seed=3)), 500, 700)]}])
    doc_id = await upload_file(u, "scan.pdf", scan)
    await ingest_all()
    d = (await u.get(f"/api/v1/me/documents/{doc_id}")).json()
    assert d["status"] == "failed" and d["error_code"] == "images_not_read", d
    monkeypatch.setattr(vision, "client_for", lambda cfg: FakeVision(cfg))
    assert (await u.post(f"/api/v1/me/documents/{doc_id}/retry")).status_code == 202
    await ingest_all()
    assert (await u.get(f"/api/v1/me/documents/{doc_id}")).json()["status"] == "ready"


async def test_disabled_vision_makes_no_calls(make_user, fake_vision):
    u = await make_user()
    assert (
        await u.put("/api/v1/me/vision-settings", json={"enabled": False, "provider": "local"})
    ).status_code == 200
    doc_id = await upload_file(u, "report.pdf", report_pdf())
    await ingest_all()
    assert fake_vision.calls == []
    q = await _quality(u, doc_id)
    assert "images_vision_off" in q["warnings"] and q["stats"]["vision_status"] == "disabled"


async def test_cloud_consent_is_required_at_ingest_time(make_user, owner_sql, fake_vision):
    """Even if a row says 'openai' (e.g. consent revoked), no cloud call happens without consent."""
    u = await make_user()
    owner_sql("INSERT INTO user_vision_settings (user_id, provider) VALUES (%(u)s, 'openai')", {"u": u.id})
    doc_id = await upload_file(u, "report.pdf", report_pdf())
    await ingest_all()
    assert fake_vision.calls == []
    assert (await _quality(u, doc_id))["stats"]["vision_status"] == "no_consent"


async def test_failed_image_is_reported(make_user, monkeypatch):
    class Flaky(FakeVision):
        async def describe(self, image, mime="image/jpeg", *, max_tokens=1200):
            if Image.open(io.BytesIO(image)).size[1] > Image.open(io.BytesIO(image)).size[0]:
                raise VisionError("HTTP 500")
            return await super().describe(image, mime)

    monkeypatch.setattr(vision, "client_for", lambda cfg: Flaky(cfg))
    u = await make_user()
    doc_id = await upload_file(u, "report.pdf", report_pdf())
    await ingest_all()
    q = await _quality(u, doc_id)
    assert q["stats"]["images_described"] == 1 and q["stats"]["images_failed"] == 1
    assert "images_failed" in q["warnings"] and q["stats"]["vision_status"] == "partial"


def test_image_warnings_unit():
    w = quality_svc.extraction_warnings("pdf", {"pages": 2, "chars": 900, "images_not_read": 3,
                                                "vision_status": "no_consent", "images_over_limit": 4}, 2)  # fmt: skip
    assert "images_vision_off" in w and "images_over_limit" in w
