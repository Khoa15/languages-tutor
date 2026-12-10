"""Validation and text extraction. Runs in a separate process (ProcessPoolExecutor) with a memory
limit and a timeout so that a malformed file cannot take tutor-api down."""

import hashlib
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field

MAX_DOCX_UNCOMPRESSED = 300 * 1024 * 1024
MAX_DOCX_ENTRIES = 5000
MAX_COMPRESSION_RATIO = 200

# Images (charts, tables, scanned pages) are read later by a Vision LLM; here we only collect them.
MIN_IMAGE_SIDE = 150  # icons, logos, bullets: not worth a vision call
MAX_IMAGES = 50  # per file (cost and time cap)
MAX_IMAGE_SIDE = 1600  # downscale before sending; enough for charts and small print
MAX_SOURCE_PIXELS = 60_000_000  # refuse to decode bigger images (decompression bombs)
SCAN_PAGE_MAX_CHARS = 40  # a PDF page with less selectable text than this is rendered as one image


class IngestError(Exception):
    """Permanent failure: do not retry. `code` is shown to the user."""

    def __init__(self, code: str, message: str):
        super().__init__(code, message)  # both args so the error pickles across the process pool
        self.code, self.message = code, message


@dataclass
class Element:
    text: str
    section: str | None = None
    page: int | None = None
    kind: str = "paragraph"  # paragraph | heading | table | image
    image: int | None = None  # index into Extracted.images when kind == "image" (text filled in later)


@dataclass
class ImageRef:
    data: bytes  # JPEG, at most MAX_IMAGE_SIDE on the long side
    sha: str
    width: int
    height: int
    page: int | None
    source: str  # embedded | page (whole PDF page rendered because it has almost no text)
    mime: str = "image/jpeg"


@dataclass
class Extracted:
    elements: list[Element] = field(default_factory=list)
    pages: int = 0
    images: list[ImageRef] = field(default_factory=list)
    # found / small / duplicate / over_limit / unreadable (+ blank pages skipped)
    image_stats: dict[str, int] = field(default_factory=dict)


class _ImageCollector:
    """Filters (too small, blank, duplicate by hash, over the per-file limit) and normalises images."""

    def __init__(self, out: Extracted):
        self.out = out
        self.seen: set[str] = set()
        self.stats = out.image_stats
        for k in ("found", "small", "duplicate", "over_limit", "unreadable"):
            self.stats.setdefault(k, 0)

    def _count(self, key: str) -> None:
        self.stats[key] = self.stats.get(key, 0) + 1

    def too_small(self, w: int, h: int) -> bool:
        return min(w, h) < MIN_IMAGE_SIDE

    def add(self, img, page: int | None, section: str | None, source: str) -> None:
        """`img` is a PIL image or a zero-arg callable returning one. Appends an image Element if kept."""
        self._count("found")
        try:
            if callable(img):
                img = img()
            w, h = img.size
            if self.too_small(w, h):
                self._count("small")
                return
            if w * h > MAX_SOURCE_PIXELS:
                self._count("unreadable")
                return
            img = _normalise(img)
            if source == "page" and _is_blank(img):
                self._count("blank")
                return
            raw = img.tobytes()
        except Exception:  # unsupported codec (EMF/WMF/JBIG2 oddities), damaged stream
            self._count("unreadable")
            return
        sha = hashlib.sha256(raw).hexdigest()
        if sha in self.seen:
            self._count("duplicate")
            return
        self.seen.add(sha)
        if len(self.out.images) >= MAX_IMAGES:
            self._count("over_limit")
            return
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85, optimize=True)
        self.out.images.append(ImageRef(buf.getvalue(), sha, img.size[0], img.size[1], page, source))
        self.out.elements.append(
            Element("", section=section, page=page, kind="image", image=len(self.out.images) - 1)
        )


def _normalise(img):
    from PIL import Image

    if img.mode not in ("RGB", "L"):
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.getchannel("A"))
            img = bg
        else:
            img = img.convert("RGB")
    if max(img.size) > MAX_IMAGE_SIDE:
        img = img.copy()
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    return img


def _is_blank(img) -> bool:
    lo, hi = img.convert("L").getextrema()
    return hi - lo < 16


def sniff(path: str, ext: str) -> None:
    """Magic bytes must match the extension."""
    with open(path, "rb") as f:
        head = f.read(8)
    if ext == "pdf" and not head.startswith(b"%PDF-"):
        raise IngestError("bad_format", "The file is not a valid PDF")
    if ext == "docx" and not head.startswith(b"PK\x03\x04"):
        raise IngestError("bad_format", "The file is not a valid DOCX")
    if ext in ("txt", "md") and (
        head.startswith(b"%PDF") or head.startswith(b"PK\x03\x04") or b"\x00" in head
    ):
        raise IngestError("bad_format", "The file is not a text file")


def _check_docx(path: str) -> None:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise IngestError("zip_bomb", "The DOCX has too many parts")
            total = 0
            for i in infos:
                total += i.file_size
                if i.compress_size and i.file_size / i.compress_size > MAX_COMPRESSION_RATIO:
                    raise IngestError("zip_bomb", "The DOCX is suspiciously compressed")
            if total > MAX_DOCX_UNCOMPRESSED:
                raise IngestError("zip_bomb", "The DOCX is too large when uncompressed")
            if "word/document.xml" not in z.namelist():
                raise IngestError("bad_format", "The file is not a valid DOCX")
    except zipfile.BadZipFile as exc:
        raise IngestError("bad_format", "The DOCX file is damaged") from exc


def _pdf(path: str) -> Extracted:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        msg = str(exc).lower()
        if "password" in msg or "security" in msg:
            raise IngestError("encrypted", "Password-protected PDFs are not supported") from exc
        raise IngestError("corrupt", "The PDF file is damaged") from exc
    import pypdfium2.raw as pdfium_c

    out = Extracted(pages=len(pdf))
    images = _ImageCollector(out)
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            tp = page.get_textpage()
            txt = tp.get_text_range()
            tp.close()
            for para in re.split(r"\n\s*\n", txt):
                if para.strip():
                    out.elements.append(Element(para, page=i + 1))
            if len(txt.strip()) < SCAN_PAGE_MAX_CHARS:
                # scanned page or a full-page chart/slide: let the vision model read the whole page
                w, h = page.get_size()
                scale = min(2.5, MAX_IMAGE_SIDE / max(1.0, w, h))
                images.add(lambda p=page, sc=scale: p.render(scale=sc).to_pil(), i + 1, None, "page")
            else:
                for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=3):
                    try:
                        pw, ph = obj.get_px_size()
                    except Exception:
                        pw = ph = 0
                    if pw and ph and images.too_small(pw, ph):
                        images.add(_Sized(pw, ph), i + 1, None, "embedded")
                        continue
                    images.add(lambda o=obj: o.get_bitmap(render=False).to_pil(), i + 1, None, "embedded")
            page.close()
    finally:
        pdf.close()
    return out


class _Sized:
    """Stand-in for an image we know is too small without decoding it."""

    def __init__(self, w: int, h: int):
        self.size = (w, h)


def _docx(path: str) -> Extracted:
    _check_docx(path)
    import docx  # python-docx parses XML with entity resolution disabled (no XXE)

    d = docx.Document(path)
    out = Extracted()
    images = _ImageCollector(out)
    section = None
    for block in d.element.body.iterchildren():
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            from docx.text.paragraph import Paragraph

            p = Paragraph(block, d)
            text = p.text.strip()
            embeds = _docx_image_rids(block)
            if not text:
                for rid in embeds:
                    _docx_image(d, rid, images, section)
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            if style.startswith("heading") or style == "title":
                section = text
                out.elements.append(Element(text, section=section, kind="heading"))
            else:
                out.elements.append(Element(text, section=section))
            for rid in embeds:
                _docx_image(d, rid, images, section)
        elif tag == "tbl":
            from docx.table import Table

            rows = [" | ".join(c.text.strip() for c in r.cells) for r in Table(block, d).rows]
            out.elements.append(Element("\n".join(rows), section=section, kind="table"))
    return out


_R_EMBED = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"


def _docx_image_rids(block) -> list[str]:
    return [b.get(_R_EMBED) for b in block.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}blip")
            if b.get(_R_EMBED)]  # fmt: skip


def _docx_image(d, rid: str, images: _ImageCollector, section: str | None) -> None:
    def load():
        from PIL import Image

        part = d.part.related_parts[rid]  # KeyError for external (linked) images: counted unreadable
        img = Image.open(io.BytesIO(part.blob))
        if img.size[0] * img.size[1] > MAX_SOURCE_PIXELS:
            return _Sized(*img.size) if min(img.size) < MIN_IMAGE_SIDE else _TooBig(img.size)
        img.load()
        return img

    images.add(load, None, section, "embedded")


class _TooBig:
    def __init__(self, size):
        self.size = size


def _text(path: str, markdown: bool) -> Extracted:
    from charset_normalizer import from_path

    best = from_path(path).best()
    if best is None:
        raise IngestError("bad_encoding", "Could not detect the text encoding")
    raw = str(best)
    out = Extracted()
    section = None
    for para in re.split(r"\n\s*\n", raw):
        para = para.strip()
        if not para:
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", para) if markdown else None
        if m and "\n" not in para:
            section = m.group(2).strip()
            out.elements.append(Element(section, section=section, kind="heading"))
        else:
            out.elements.append(Element(para, section=section))
    return out


_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean(ex: Extracted) -> Extracted:
    """NFC, strip control chars, join hyphenated line breaks, drop repeated headers/footers."""
    line_pages: dict[str, set[int]] = {}
    for e in ex.elements:
        if e.page is not None:
            for line in e.text.splitlines():
                s = line.strip()
                if 0 < len(s) < 80:
                    line_pages.setdefault(s, set()).add(e.page)
    repeated = {line for line, pages in line_pages.items() if ex.pages >= 4 and len(pages) > ex.pages * 0.5}
    cleaned = []
    for e in ex.elements:
        t = unicodedata.normalize("NFC", e.text)
        t = _CTRL.sub("", t)
        t = re.sub(r"(\w)-\n(\w)", r"\1\2", t)
        if repeated:
            t = "\n".join(line for line in t.splitlines() if line.strip() not in repeated)
        t = re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", t)).strip()
        if t or e.image is not None:
            cleaned.append(Element(t, e.section, e.page, e.kind, e.image))
    return Extracted(cleaned, ex.pages, ex.images, ex.image_stats)


def extract(path: str, ext: str) -> Extracted:
    sniff(path, ext)
    if ext == "pdf":
        ex = _pdf(path)
    elif ext == "docx":
        ex = _docx(path)
    else:
        ex = _text(path, markdown=ext == "md")
    ex = clean(ex)
    if not ex.elements:  # neither text nor any readable image
        raise IngestError("no_text", "No text or readable images were found in the file")
    return ex


def limit_memory(max_bytes: int) -> None:
    """ProcessPool initializer: cap the worker's address space."""
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (max_bytes, max_bytes))
    except (ImportError, ValueError, OSError):
        pass
