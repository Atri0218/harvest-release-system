from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.core.database import SessionLocal, get_db
from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument, KnowledgeDocumentVersion
from app.models.system import User
from app.rag.vector_store import vector_store
from app.schemas.common import MessageResponse, Page
from app.schemas.knowledge import (
    AskRequest,
    AskResponse,
    ChunkOut,
    DocumentOut,
    KnowledgeStats,
    SearchRequest,
    SearchResponse,
)
from app.services.answer_service import ask_knowledge
from app.services.ingest_service import delete_document_assets, ingest_document, save_upload
from app.services.retrieval_service import search_knowledge


router = APIRouter(prefix="/knowledge", tags=["知识库"])

BACKEND_DIR = Path(__file__).resolve().parents[3]
# 质量放行员同样需要维护本基地的制度与检测规范，读写权限一并下放
KNOWLEDGE_MANAGERS = ("admin", "data_steward", "qc")


def _relative_source(path: str | None) -> str | None:
    """来源路径统一显示为 backend 下的相对路径，避免把服务器盘符暴露给前端。"""
    if not path:
        return None
    try:
        return str(Path(path).resolve().relative_to(BACKEND_DIR))
    except ValueError:
        return Path(path).name


def _run_ingest(document_id: int, path: Path, filename: str) -> None:
    db = SessionLocal()
    try:
        ingest_document(db, document_id, path, filename=filename)
    finally:
        db.close()


def _document_out(db: Session, document: KnowledgeDocument) -> DocumentOut:
    chunk_count = int(
        db.scalar(
            select(func.count(KnowledgeChunk.id)).where(
                KnowledgeChunk.document_id == document.id,
                KnowledgeChunk.is_current == 1,
            )
        )
        or 0
    )
    version = (
        db.get(KnowledgeDocumentVersion, document.current_version_id)
        if document.current_version_id
        else None
    )
    payload = DocumentOut.model_validate(document).model_dump()
    payload.update(
        chunk_count=chunk_count,
        char_count=len(version.extracted_text) if version and version.extracted_text else 0,
        version_no=version.version_no if version else None,
        embedding_model=settings.ollama_embed_model if document.status == "ready" else None,
        source_path=_relative_source(version.file_path if version else None),
    )
    return DocumentOut(**payload)


@router.get("/documents", response_model=Page[DocumentOut])
def get_documents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    status: str | None = None,
    keyword: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[DocumentOut]:
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.status != "deleted")
    count_stmt = select(func.count(KnowledgeDocument.id)).where(
        KnowledgeDocument.status != "deleted"
    )
    filters = []
    if status:
        filters.append(KnowledgeDocument.status == status)
    if keyword:
        pattern = f"%{keyword.strip()}%"
        filters.append(
            or_(
                KnowledgeDocument.filename.like(pattern),
                KnowledgeDocument.title.like(pattern),
            )
        )
    if user.role != "admin":
        filters.append(
            (KnowledgeDocument.visibility == "global")
            | (KnowledgeDocument.base_id == user.base_id)
        )
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(KnowledgeDocument.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[_document_out(db, item) for item in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def _scope_filters(user: User) -> list:
    filters: list = [KnowledgeDocument.status != "deleted"]
    if user.role != "admin":
        filters.append(
            (KnowledgeDocument.visibility == "global")
            | (KnowledgeDocument.base_id == user.base_id)
        )
    return filters


@router.get("/stats", response_model=KnowledgeStats)
def get_stats(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> KnowledgeStats:
    """知识库概览：文档、分块、向量与嵌入服务状态。"""
    scope = _scope_filters(user)
    counts = dict(
        db.execute(
            select(KnowledgeDocument.status, func.count(KnowledgeDocument.id))
            .where(*scope)
            .group_by(KnowledgeDocument.status)
        ).all()
    )
    doc_ids = select(KnowledgeDocument.id).where(*scope)
    chunk_total = int(
        db.scalar(
            select(func.count(KnowledgeChunk.id)).where(
                KnowledgeChunk.is_current == 1,
                KnowledgeChunk.document_id.in_(doc_ids),
            )
        )
        or 0
    )
    texts = db.execute(
        select(KnowledgeDocumentVersion.extracted_text)
        .join(
            KnowledgeDocument,
            KnowledgeDocument.current_version_id == KnowledgeDocumentVersion.id,
        )
        .where(*scope)
    ).scalars()
    char_total = sum(len(text) for text in texts if text)
    try:
        vector_total = int(vector_store.collection.count())
    except Exception:  # Chroma 目录损坏或未初始化时不应拖垮整页
        vector_total = 0
    failed = int(counts.get("failed", 0))
    if vector_total == 0:
        status_text = "未建立索引"
    elif failed:
        status_text = f"{failed} 份失败"
    else:
        status_text = "正常"
    return KnowledgeStats(
        document_total=sum(int(value) for value in counts.values()),
        ready_count=int(counts.get("ready", 0)),
        processing_count=int(counts.get("processing", 0)),
        failed_count=failed,
        chunk_total=chunk_total,
        char_total=char_total,
        vector_total=vector_total,
        embedding_model=settings.ollama_embed_model,
        chat_model=settings.chat_model,
        embedding_status=status_text,
        embedding_ready=vector_total > 0 and failed == 0,
    )


@router.post("/documents", response_model=DocumentOut)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    visibility: Literal["global", "base"] = Form(default="global"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*KNOWLEDGE_MANAGERS)),
) -> DocumentOut:
    content = await file.read()
    path = save_upload(file.filename or "document", content)
    document = KnowledgeDocument(
        title=Path(file.filename or "document").stem,
        filename=file.filename or path.name,
        file_ext=path.suffix.lower(),
        status="processing",
        visibility=visibility,
        base_id=user.base_id if visibility == "base" else None,
        created_by=user.username,
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    background_tasks.add_task(
        _run_ingest,
        document.id,
        path,
        file.filename or path.name,
    )
    return _document_out(db, document)


@router.put("/documents/{document_id}", response_model=DocumentOut)
async def replace_document(
    document_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    visibility: Literal["global", "base"] = Form(default="global"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*KNOWLEDGE_MANAGERS)),
) -> DocumentOut:
    document = db.get(KnowledgeDocument, document_id)
    if document is None or document.status == "deleted":
        raise AppError("DOCUMENT_NOT_FOUND", "文档不存在", 404)
    if (
        user.role != "admin"
        and document.visibility != "global"
        and document.base_id != user.base_id
    ):
        raise AppError("DOCUMENT_NOT_FOUND", "文档不存在", 404)
    content = await file.read()
    path = save_upload(file.filename or document.filename, content)
    document.filename = file.filename or path.name
    document.file_ext = path.suffix.lower()
    document.title = Path(document.filename).stem
    document.visibility = visibility
    document.base_id = user.base_id if visibility == "base" else None
    document.status = "processing"
    document.failed_reason = None
    db.commit()
    db.refresh(document)
    background_tasks.add_task(_run_ingest, document.id, path, document.filename)
    return _document_out(db, document)


@router.post("/documents/{document_id}/reindex", response_model=DocumentOut)
def reindex_document(
    document_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*KNOWLEDGE_MANAGERS)),
) -> DocumentOut:
    from app.models.knowledge import KnowledgeDocumentVersion

    document = db.get(KnowledgeDocument, document_id)
    if document is None or document.status == "deleted":
        raise AppError("DOCUMENT_NOT_FOUND", "文档不存在", 404)
    version = (
        db.get(KnowledgeDocumentVersion, document.current_version_id)
        if document.current_version_id
        else None
    )
    if version is None or not Path(version.file_path).exists():
        raise AppError("SOURCE_FILE_MISSING", "当前版本源文件不存在，请重新上传", 409)
    document.status = "processing"
    document.failed_reason = None
    db.commit()
    db.refresh(document)
    background_tasks.add_task(_run_ingest, document.id, Path(version.file_path), document.filename)
    return _document_out(db, document)


@router.get("/documents/{document_id}/chunks", response_model=list[ChunkOut])
def get_chunks(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[ChunkOut]:
    document = db.get(KnowledgeDocument, document_id)
    if document is None or document.status == "deleted":
        raise AppError("DOCUMENT_NOT_FOUND", "文档不存在", 404)
    if (
        user.role != "admin"
        and document.visibility != "global"
        and document.base_id != user.base_id
    ):
        raise AppError("DOCUMENT_NOT_FOUND", "文档不存在", 404)
    rows = db.scalars(
        select(KnowledgeChunk)
        .where(
            KnowledgeChunk.document_id == document_id,
            KnowledgeChunk.is_current == 1,
        )
        .order_by(KnowledgeChunk.chunk_no)
    ).all()
    return [ChunkOut.model_validate(row) for row in rows]


@router.delete("/documents/{document_id}", response_model=MessageResponse)
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*KNOWLEDGE_MANAGERS)),
) -> MessageResponse:
    document = db.get(KnowledgeDocument, document_id)
    if document is None or document.status == "deleted":
        raise AppError("DOCUMENT_NOT_FOUND", "文档不存在", 404)
    if (
        user.role != "admin"
        and document.visibility != "global"
        and document.base_id != user.base_id
    ):
        raise AppError("DOCUMENT_NOT_FOUND", "文档不存在", 404)
    # 索引任务正在写片段时删除会与它争行锁（MySQL 1213），直接拦下比让用户重试更清楚
    if document.status == "processing":
        raise AppError("DOCUMENT_BUSY", "文档正在建立索引，请稍后再删除", 409)
    paths = [version.file_path for version in document.versions]
    document.status = "deleted"
    document.current_version_id = None
    db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == document.id).update(
        {KnowledgeChunk.is_current: 0},
        synchronize_session=False,
    )
    db.commit()
    for path in paths:
        delete_document_assets(path, document_id)
    return MessageResponse(message="文档已删除，历史片段不再参与检索")


@router.post("/search", response_model=SearchResponse)
def post_search(
    payload: SearchRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SearchResponse:
    items = search_knowledge(
        db,
        payload.query,
        top_k=payload.top_k,
        user=user,
        mode=payload.mode,
    )
    return SearchResponse(items=items, query=payload.query, top_k=payload.top_k)


@router.post("/ask", response_model=AskResponse)
def post_ask(
    payload: AskRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AskResponse:
    return ask_knowledge(
        db,
        payload.question,
        top_k=payload.top_k,
        user=user,
        mode=payload.mode,
    )
