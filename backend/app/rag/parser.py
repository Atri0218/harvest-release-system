from dataclasses import dataclass
from pathlib import Path

import fitz
from docx import Document

from app.core.exceptions import AppError


PARSER_VERSION = "1.0"


@dataclass(slots=True)
class ParsedSegment:
    text: str
    page_no: int | None = None
    section: str | None = None


def parse_document(path: Path) -> list[ParsedSegment]:
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        return _parse_text(path)
    if suffix == ".pdf":
        return _parse_pdf(path)
    if suffix == ".docx":
        return _parse_docx(path)
    raise AppError("UNSUPPORTED_FILE_TYPE", "仅支持 TXT、Markdown、PDF 和 DOCX", 422)


def _parse_text(path: Path) -> list[ParsedSegment]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    if not raw.strip():
        raise AppError("EMPTY_DOCUMENT", "文档没有可提取的文本", 422)
    segments: list[ParsedSegment] = []
    section: str | None = None
    buffer: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            if buffer:
                segments.append(ParsedSegment("\n".join(buffer), section=section))
                buffer = []
            section = stripped.lstrip("#").strip() or None
        buffer.append(line)
    if buffer:
        segments.append(ParsedSegment("\n".join(buffer), section=section))
    return segments


def _parse_pdf(path: Path) -> list[ParsedSegment]:
    try:
        document = fitz.open(path)
    except Exception as exc:
        raise AppError("PDF_PARSE_FAILED", "PDF 文件无法解析", 422) from exc
    segments: list[ParsedSegment] = []
    try:
        for page_index, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
            if text:
                segments.append(
                    ParsedSegment(
                        text=text,
                        page_no=page_index,
                        section=f"第 {page_index} 页",
                    )
                )
    finally:
        document.close()
    if not segments:
        raise AppError("EMPTY_DOCUMENT", "PDF 没有可提取的文本，可能是扫描件", 422)
    return segments


def _parse_docx(path: Path) -> list[ParsedSegment]:
    try:
        document = Document(path)
    except Exception as exc:
        raise AppError("DOCX_PARSE_FAILED", "DOCX 文件无法解析", 422) from exc
    segments: list[ParsedSegment] = []
    section: str | None = None
    buffer: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style_name = paragraph.style.name.lower() if paragraph.style else ""
        if style_name.startswith("heading"):
            if buffer:
                segments.append(ParsedSegment("\n".join(buffer), section=section))
                buffer = []
            section = text
        buffer.append(text)
    if buffer:
        segments.append(ParsedSegment("\n".join(buffer), section=section))
    if not segments:
        raise AppError("EMPTY_DOCUMENT", "DOCX 没有可提取的文本", 422)
    return segments
