from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CHAR,
    DATETIME,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.mixins import utcnow


class KnowledgeDocument(Base):
    __tablename__ = "t_kb_document"
    __table_args__ = (Index("ix_kb_document_scope", "base_id", "visibility", "status"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="processing", nullable=False)
    visibility: Mapped[str] = mapped_column(String(20), default="global", nullable=False)
    base_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    current_version_id: Mapped[int | None] = mapped_column(BigInteger)
    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    failed_reason: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    versions: Mapped[list["KnowledgeDocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )


class KnowledgeDocumentVersion(Base):
    __tablename__ = "t_kb_document_version"
    __table_args__ = (
        Index("ix_kb_version_document", "document_id", "version_no", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_kb_document.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(Text)
    parser_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    document: Mapped[KnowledgeDocument] = relationship(back_populates="versions")
    chunks: Mapped[list["KnowledgeChunk"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )


class KnowledgeChunk(Base):
    __tablename__ = "t_kb_chunk"
    __table_args__ = (
        Index("ix_kb_chunk_document_current", "document_id", "is_current"),
        Index("ix_kb_chunk_version_no", "version_id", "chunk_no"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_kb_document.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_kb_document_version.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_no: Mapped[int] = mapped_column(Integer, nullable=False)
    page_no: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(String(255))
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_current: Mapped[int] = mapped_column(TINYINT, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    version: Mapped[KnowledgeDocumentVersion] = relationship(back_populates="chunks")


class KnowledgeEvalCase(Base):
    __tablename__ = "t_kb_eval_case"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    retrieval_type: Mapped[str] = mapped_column(
        String(30),
        default="unrestricted",
        nullable=False,
    )
    min_chunks: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    min_documents: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reference_answer: Mapped[str | None] = mapped_column(Text)
    expected_files: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    forbidden_phrases: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    enabled: Mapped[int] = mapped_column(TINYINT, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


class KnowledgeEvalRun(Base):
    __tablename__ = "t_kb_eval_run"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)
    model: Mapped[str | None] = mapped_column(String(80))
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    passed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    avg_latency_ms: Mapped[int | None] = mapped_column(Integer)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DATETIME)
    created_by: Mapped[str] = mapped_column(String(50), nullable=False)

    results: Mapped[list["KnowledgeEvalResult"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )


class KnowledgeEvalResult(Base):
    __tablename__ = "t_kb_eval_result"
    __table_args__ = (Index("ix_kb_eval_result_run", "run_id", "case_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_kb_eval_run.id", ondelete="CASCADE"),
        nullable=False,
    )
    case_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    retrieved_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    citations_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )
    checks_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    passed: Mapped[int] = mapped_column(TINYINT, default=0, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(50))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    manual_judgement: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False,
    )
    manual_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    run: Mapped[KnowledgeEvalRun] = relationship(back_populates="results")
