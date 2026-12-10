"""Validation and text extraction. Runs in a separate process (ProcessPoolExecutor) with a memory
limit and a timeout so that a malformed file cannot take tutor-api down."""

import re
import unicodedata
import zipfile
from dataclasses import dataclass, field

MAX_DOCX_UNCOMPRESSED = 300 * 1024 * 1024
MAX_DOCX_ENTRIES = 5000
MAX_COMPRESSION_RATIO = 200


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
    kind: str = "paragraph"  # paragraph | heading | table


@dataclass
class Extracted:
    elements: list[Element] = field(default_factory=list)
    pages: int = 0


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
    out = Extracted(pages=len(pdf))
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            tp = page.get_textpage()
            txt = tp.get_text_range()
            tp.close()
            page.close()
            for para in re.split(r"\n\s*\n", txt):
                if para.strip():
                    out.elements.append(Element(para, page=i + 1))
    finally:
        pdf.close()
    return out


def _docx(path: str) -> Extracted:
    _check_docx(path)
    import docx  # python-docx parses XML with entity resolution disabled (no XXE)

    d = docx.Document(path)
    out = Extracted()
    section = None
    for block in d.element.body.iterchildren():
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            from docx.text.paragraph import Paragraph

            p = Paragraph(block, d)
            text = p.text.strip()
            if not text:
                continue
            style = (p.style.name or "").lower() if p.style is not None else ""
            if style.startswith("heading") or style == "title":
                section = text
                out.elements.append(Element(text, section=section, kind="heading"))
            else:
                out.elements.append(Element(text, section=section))
        elif tag == "tbl":
            from docx.table import Table

            rows = [" | ".join(c.text.strip() for c in r.cells) for r in Table(block, d).rows]
            out.elements.append(Element("\n".join(rows), section=section, kind="table"))
    return out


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
        if t:
            cleaned.append(Element(t, e.section, e.page, e.kind))
    return Extracted(cleaned, ex.pages)


def extract(path: str, ext: str) -> Extracted:
    sniff(path, ext)
    if ext == "pdf":
        ex = _pdf(path)
    elif ext == "docx":
        ex = _docx(path)
    else:
        ex = _text(path, markdown=ext == "md")
    ex = clean(ex)
    if not ex.elements:
        raise IngestError("no_text", "No text could be extracted (scanned PDFs are not supported yet)")
    return ex


def limit_memory(max_bytes: int) -> None:
    """ProcessPool initializer: cap the worker's address space."""
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (max_bytes, max_bytes))
    except (ImportError, ValueError, OSError):
        pass
