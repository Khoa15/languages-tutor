"""Section-first chunking, then recursive splitting to ~400-600 tokens with ~12% overlap."""

import re
from dataclasses import dataclass

from tutor.ingest.extract import Element

TARGET_TOKENS = 500
MAX_TOKENS = 600
OVERLAP = 0.12


def tokens(text: str) -> int:
    return max(1, round(len(text.split()) * 1.3))


@dataclass
class Chunk:
    seq: int
    content: str
    section: str | None
    page: int | None
    token_count: int


def _split_long(text: str) -> list[str]:
    if tokens(text) <= MAX_TOKENS:
        return [text]
    for sep in (r"\n", r"(?<=[.!?])\s+", r"\s+"):
        parts = [p for p in re.split(sep, text) if p.strip()]
        if len(parts) > 1:
            out, buf = [], ""
            for p in parts:
                cand = f"{buf} {p}".strip() if buf else p
                if tokens(cand) > TARGET_TOKENS and buf:
                    out.append(buf)
                    buf = p
                else:
                    buf = cand
            if buf:
                out.append(buf)
            return [s for piece in out for s in _split_long(piece)]
    words = text.split()
    step = int(TARGET_TOKENS / 1.3)
    return [" ".join(words[i : i + step]) for i in range(0, len(words), step)]


def chunk(elements: list[Element]) -> list[Chunk]:
    # group consecutive elements by section
    groups: list[tuple[str | None, int | None, list[str]]] = []
    for e in elements:
        if e.kind == "heading":
            groups.append((e.section, e.page, [e.text]))
            continue
        if groups and groups[-1][0] == e.section:
            groups[-1][2].append(e.text)
        else:
            groups.append((e.section, e.page, [e.text]))
    chunks: list[Chunk] = []
    for section, page, texts in groups:
        pieces = [p for t in texts for p in _split_long(t)]
        buf: list[str] = []
        for p in pieces:
            if buf and tokens(" ".join(buf + [p])) > TARGET_TOKENS:
                content = "\n".join(buf)
                chunks.append(Chunk(len(chunks), content, section, page, tokens(content)))
                # overlap: carry the tail of the previous chunk
                tail_words = content.split()[-int(TARGET_TOKENS * OVERLAP / 1.3) :]
                buf = [" ".join(tail_words)] if tail_words else []
            buf.append(p)
        if buf:
            content = "\n".join(buf)
            if (
                chunks
                and chunks[-1].section == section
                and tokens(content) < 60
                and chunks[-1].token_count < MAX_TOKENS - 60
            ):
                prev = chunks[-1]
                merged = prev.content + "\n" + content
                chunks[-1] = Chunk(prev.seq, merged, section, prev.page, tokens(merged))
            else:
                chunks.append(Chunk(len(chunks), content, section, page, tokens(content)))
    return chunks
