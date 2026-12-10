from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.system import User
from app.rag.bm25 import BM25Index
from app.rag.ollama_embedder import embedder
from app.rag.vector_store import vector_store
from app.schemas.knowledge import RetrievedChunk


def _scope_rows(
    db: Session,
    user: User | None,
    chunk_ids: list[str] | None = None,
) -> list[tuple[KnowledgeChunk, KnowledgeDocument]]:
    stmt = (
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(
            KnowledgeChunk.is_current == 1,
            KnowledgeDocument.status == "ready",
        )
    )
    if chunk_ids is not None:
        if not chunk_ids:
            return []
        stmt = stmt.where(KnowledgeChunk.id.in_(chunk_ids))
    if user and user.role != "admin":
        stmt = stmt.where(
            (KnowledgeDocument.visibility == "global")
            | (KnowledgeDocument.base_id == user.base_id)
        )
    return db.execute(stmt).all()


def _to_result(
    chunk: KnowledgeChunk,
    document: KnowledgeDocument,
    score: float,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=document.id,
        document_title=document.title,
        version_id=chunk.version_id,
        chunk_no=chunk.chunk_no,
        page_no=chunk.page_no,
        section=chunk.section,
        score=round(score, 4),
        content=chunk.content,
    )


def _vector_results(
    db: Session,
    query: str,
    *,
    limit: int,
    user: User | None,
) -> list[RetrievedChunk]:
    query_embedding = embedder.embed([query])[0]
    candidates = vector_store.query(query_embedding, max(limit, settings.rag_candidate_n))
    ids = [item["chunk_id"] for item in candidates]
    allowed = {chunk.id: (chunk, document) for chunk, document in _scope_rows(db, user, ids)}
    results: list[RetrievedChunk] = []
    for candidate in candidates:
        row = allowed.get(candidate["chunk_id"])
        if row is None:
            continue
        score = max(0.0, min(1.0, 1.0 - candidate["distance"]))
        if score < settings.rag_min_score:
            continue
        results.append(_to_result(row[0], row[1], score))
        if len(results) >= limit:
            break
    return results


def _bm25_results(
    db: Session,
    query: str,
    *,
    limit: int,
    user: User | None,
) -> list[RetrievedChunk]:
    rows = _scope_rows(db, user)
    if not rows:
        return []
    index = BM25Index([chunk.content for chunk, _ in rows])
    scores = index.scores(query)
    maximum = max(scores, default=0.0)
    ranked = sorted(zip(rows, scores, strict=False), key=lambda item: item[1], reverse=True)
    results: list[RetrievedChunk] = []
    for (chunk, document), score in ranked:
        if score <= 0:
            continue
        normalized = score / maximum if maximum else 0.0
        results.append(_to_result(chunk, document, normalized))
        if len(results) >= limit:
            break
    return results


def _reciprocal_rank_fusion(
    vector_results: list[RetrievedChunk],
    bm25_results: list[RetrievedChunk],
    *,
    limit: int,
) -> list[RetrievedChunk]:
    scores: defaultdict[str, float] = defaultdict(float)
    by_id: dict[str, RetrievedChunk] = {}
    for rank, item in enumerate(vector_results, start=1):
        scores[item.chunk_id] += 1 / (settings.bm25_rrf_k + rank)
        by_id[item.chunk_id] = item
    for rank, item in enumerate(bm25_results, start=1):
        scores[item.chunk_id] += 1 / (settings.bm25_rrf_k + rank)
        by_id[item.chunk_id] = item
    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [
        by_id[chunk_id].model_copy(update={"score": round(score * 1000, 4)})
        for chunk_id, score in ordered[:limit]
    ]


def search_knowledge(
    db: Session,
    query: str,
    *,
    top_k: int,
    user: User | None = None,
    mode: str | None = None,
) -> list[RetrievedChunk]:
    selected_mode = mode or settings.rag_default_mode
    if selected_mode == "vector":
        return _vector_results(db, query, limit=top_k, user=user)
    if selected_mode == "bm25":
        return _bm25_results(db, query, limit=top_k, user=user)
    try:
        vector_results = _vector_results(
            db,
            query,
            limit=max(top_k, settings.rag_candidate_n),
            user=user,
        )
    except AppError:
        vector_results = []
    bm25_results = _bm25_results(
        db,
        query,
        limit=max(top_k, settings.rag_candidate_n),
        user=user,
    )
    return _reciprocal_rank_fusion(vector_results, bm25_results, limit=top_k)
