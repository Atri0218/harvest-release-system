import re
from dataclasses import dataclass

from app.rag.parser import ParsedSegment


@dataclass(slots=True)
class ChunkDraft:
    chunk_no: int
    page_no: int | None
    section: str | None
    char_start: int
    char_end: int
    content: str


def chunk_segments(
    segments: list[ParsedSegment],
    *,
    chunk_size: int = 600,
    overlap: int = 80,
) -> list[ChunkDraft]:
    chunks: list[ChunkDraft] = []
    chunk_no = 0
    for segment in segments:
        text = re.sub(r"[ \t]+", " ", segment.text).strip()
        if not text:
            continue
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                candidate = max(
                    text.rfind("。", start, end),
                    text.rfind("；", start, end),
                    text.rfind("\n", start, end),
                )
                if candidate >= start + int(chunk_size * 0.55):
                    end = candidate + 1
            content = text[start:end].strip()
            if content:
                chunk_no += 1
                chunks.append(
                    ChunkDraft(
                        chunk_no=chunk_no,
                        page_no=segment.page_no,
                        section=segment.section,
                        char_start=start,
                        char_end=end,
                        content=content,
                    )
                )
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
    return chunks
