import hashlib
import shutil
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentVersion,
)
from app.rag.chunker import chunk_segments
from app.rag.ollama_embedder import embedder
from app.rag.parser import PARSER_VERSION, parse_document
from app.rag.vector_store import vector_store


ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}


def save_upload(filename: str, content: bytes) -> Path:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise AppError("UNSUPPORTED_FILE_TYPE", "仅支持 TXT、Markdown、PDF 和 DOCX", 422)
    if not content:
        raise AppError("EMPTY_FILE", "上传文件为空", 400)
    if len(content) > settings.upload_max_mb * 1024 * 1024:
        raise AppError(
            "FILE_TOO_LARGE",
            f"文件不能超过 {settings.upload_max_mb} MB",
            422,
        )
    upload_dir = settings.resolve_path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{uuid.uuid4().hex}{suffix}"
    path.write_bytes(content)
    return path


def ingest_document(
    db: Session,
    document_id: int,
    path: Path,
    *,
    filename: str,
) -> None:
    document = db.get(KnowledgeDocument, document_id)
    if document is None:
        return
    try:
        segments = parse_document(path)
        drafts = chunk_segments(segments)
        if not drafts:
            raise AppError("EMPTY_DOCUMENT", "文档没有可建立索引的文本", 422)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        latest = db.scalar(
            select(KnowledgeDocumentVersion)
            .where(KnowledgeDocumentVersion.document_id == document.id)
            .order_by(KnowledgeDocumentVersion.version_no.desc())
            .limit(1)
        )
        version_no = (latest.version_no if latest else 0) + 1
        extracted_text = "\n\n".join(segment.text for segment in segments)
        version = KnowledgeDocumentVersion(
            document_id=document.id,
            version_no=version_no,
            file_path=str(path),
            file_hash=digest,
            extracted_text=extracted_text,
            parser_version=PARSER_VERSION,
        )
        db.add(version)
        db.flush()
        chunk_rows: list[KnowledgeChunk] = []
        for draft in drafts:
            chunk_id = f"{document.id}:{version.id}:{draft.chunk_no:04d}"
            chunk_rows.append(
                KnowledgeChunk(
                    id=chunk_id,
                    document_id=document.id,
                    version_id=version.id,
                    chunk_no=draft.chunk_no,
                    page_no=draft.page_no,
                    section=draft.section,
                    char_start=draft.char_start,
                    char_end=draft.char_end,
                    content=draft.content,
                    is_current=1,
                )
            )
        db.add_all(chunk_rows)
        embeddings = embedder.embed([chunk.content for chunk in chunk_rows])
        vector_store.upsert(
            ids=[chunk.id for chunk in chunk_rows],
            embeddings=embeddings,
            documents=[chunk.content for chunk in chunk_rows],
            metadatas=[
                {
                    "document_id": document.id,
                    "version_id": version.id,
                    "chunk_id": chunk.id,
                    "chunk_no": chunk.chunk_no,
                    "page_no": chunk.page_no or 0,
                    "section": chunk.section or "",
                    "visibility": document.visibility,
                    "base_id": document.base_id or 0,
                    "embedding_model": settings.ollama_embed_model,
                }
                for chunk in chunk_rows
            ],
        )
        old_version_id = document.current_version_id
        if old_version_id:
            db.query(KnowledgeChunk).filter(
                KnowledgeChunk.document_id == document.id,
                KnowledgeChunk.version_id != version.id,
            ).update({KnowledgeChunk.is_current: 0}, synchronize_session=False)
            vector_store.delete_version(old_version_id)
        document.current_version_id = version.id
        document.status = "ready"
        document.failed_reason = None
        document.title = Path(filename).stem
        db.commit()
    except AppError as exc:
        db.rollback()
        document = db.get(KnowledgeDocument, document_id)
        if document:
            document.status = "failed"
            document.failed_reason = exc.message[:500]
            db.commit()
    except Exception as exc:
        db.rollback()
        document = db.get(KnowledgeDocument, document_id)
        if document:
            document.status = "failed"
            document.failed_reason = f"处理失败：{type(exc).__name__}"[:500]
            db.commit()


def delete_document_assets(path: str, document_id: int) -> None:
    try:
        vector_store.delete_document(document_id)
    finally:
        file_path = Path(path)
        if file_path.exists() and file_path.is_file():
            file_path.unlink(missing_ok=True)
