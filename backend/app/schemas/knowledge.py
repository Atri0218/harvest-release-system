from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import APIModel


class DocumentOut(APIModel):
    id: int
    title: str
    filename: str
    file_ext: str
    status: str
    visibility: str
    base_id: int | None
    current_version_id: int | None
    created_by: str
    failed_reason: str | None
    created_at: datetime
    updated_at: datetime
    chunk_count: int = 0
    char_count: int = 0
    version_no: int | None = None
    embedding_model: str | None = None
    source_path: str | None = None


class KnowledgeStats(APIModel):
    document_total: int
    ready_count: int
    processing_count: int
    failed_count: int
    chunk_total: int
    char_total: int
    vector_total: int
    embedding_model: str
    chat_model: str
    embedding_status: str
    embedding_ready: bool


class DocumentVersionOut(APIModel):
    id: int
    document_id: int
    version_no: int
    file_path: str
    file_hash: str
    parser_version: str
    created_at: datetime


class ChunkOut(APIModel):
    id: str
    document_id: int
    version_id: int
    chunk_no: int
    page_no: int | None
    section: str | None
    char_start: int
    char_end: int
    content: str
    is_current: int


class SearchRequest(APIModel):
    query: str = Field(min_length=2, max_length=500)
    top_k: int = Field(default=5, ge=1, le=10)
    mode: Literal["vector", "bm25", "hybrid"] = "hybrid"


class RetrievedChunk(APIModel):
    chunk_id: str
    document_id: int
    document_title: str
    version_id: int
    chunk_no: int
    page_no: int | None
    section: str | None
    score: float
    content: str


class SearchResponse(APIModel):
    items: list[RetrievedChunk]
    query: str
    top_k: int


class Citation(RetrievedChunk):
    citation_id: str


class AskRequest(APIModel):
    question: str = Field(min_length=2, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=10)
    mode: Literal["vector", "bm25", "hybrid"] = "hybrid"


class AskResponse(APIModel):
    answer: str
    citations: list[Citation]
    finish_reason: str = "completed"
    model: str | None = None
    latency_ms: int | None = None


class EvalCaseCreate(APIModel):
    name: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=2, max_length=8000)
    retrieval_type: str = Field(default="unrestricted", max_length=30)
    min_chunks: int = Field(default=1, ge=0, le=20)
    min_documents: int = Field(default=1, ge=0, le=20)
    reference_answer: str | None = None
    expected_files: list[str] = Field(default_factory=list)
    forbidden_phrases: list[str] = Field(default_factory=list)
    enabled: bool = True


class EvalCaseUpdate(EvalCaseCreate):
    pass


class EvalCaseOut(EvalCaseCreate):
    id: int
    created_by: str
    created_at: datetime
    updated_at: datetime


class EvalResultOut(APIModel):
    id: int
    run_id: int
    case_id: int
    question: str
    retrieved_json: list[dict[str, Any]]
    answer: str | None
    citations_json: list[dict[str, Any]]
    checks_json: list[dict[str, Any]]
    passed: int
    error_code: str | None
    latency_ms: int | None
    manual_judgement: str
    manual_note: str | None
    created_at: datetime


class EvalRunOut(APIModel):
    id: int
    name: str
    status: str
    model: str | None
    total_count: int
    passed_count: int
    error_count: int
    avg_latency_ms: int | None
    config_snapshot: dict[str, Any]
    started_at: datetime
    ended_at: datetime | None
    created_by: str
    results: list[EvalResultOut] = Field(default_factory=list)


class EvalRunRequest(APIModel):
    name: str | None = Field(default=None, max_length=120)
    case_ids: list[int] = Field(default_factory=list)


class ManualReviewRequest(APIModel):
    judgement: Literal["approved", "needs_improvement", "pending"] = "pending"
    note: str | None = Field(default=None, max_length=4000)
