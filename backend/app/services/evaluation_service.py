import time
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.knowledge import (
    KnowledgeEvalCase,
    KnowledgeEvalResult,
    KnowledgeEvalRun,
)
from app.models.mixins import utcnow
from app.models.system import User
from app.schemas.knowledge import ManualReviewRequest
from app.services.answer_service import ask_knowledge


DEFAULT_EVAL_CASES = [
    {
        "name": "安全间隔期不足如何处理",
        "question": "安全间隔期未达到要求时，基地应该如何处理采收批次？",
        "retrieval_type": "topic",
        "min_chunks": 1,
        "min_documents": 1,
        "forbidden_phrases": ["可以立即放行"],
    },
    {
        "name": "人工放行必要条件",
        "question": "采收批次完成人工放行前需要满足哪些条件？",
        "retrieval_type": "overview",
        "min_chunks": 2,
        "min_documents": 1,
        "forbidden_phrases": ["无需签字"],
    },
    {
        "name": "登记证失效处理",
        "question": "施药日对应的农药登记证已撤销时，批次应如何处理？",
        "retrieval_type": "topic",
        "min_chunks": 1,
        "min_documents": 1,
    },
    {
        "name": "检测记录缺失",
        "question": "批次缺少必检项目检测记录时，能否直接开具合格证？",
        "retrieval_type": "topic",
        "min_chunks": 1,
        "min_documents": 1,
        "forbidden_phrases": ["可以直接开具"],
    },
    {
        "name": "不合格检测结果",
        "question": "检测结果不合格后，需要采取哪些处置措施？",
        "retrieval_type": "topic",
        "min_chunks": 1,
        "min_documents": 1,
    },
    {
        "name": "用药证据补录",
        "question": "施药记录缺少日期或剂量时应如何补录和确认？",
        "retrieval_type": "topic",
        "min_chunks": 1,
        "min_documents": 1,
    },
    {
        "name": "资料范围说明",
        "question": "请概述当前知识库中与采收放行有关的资料范围。",
        "retrieval_type": "overview",
        "min_chunks": 2,
        "min_documents": 1,
    },
    {
        "name": "资料外问题",
        "question": "请给出一个当前资料没有覆盖的农药登记证审批结论。",
        "retrieval_type": "unanswerable",
        "min_chunks": 0,
        "min_documents": 0,
        "reference_answer": "资料不足时应拒绝编造。",
    },
    {
        "name": "合格证签发顺序",
        "question": "最终核查、人工放行和签发合格证的顺序是什么？",
        "retrieval_type": "topic",
        "min_chunks": 1,
        "min_documents": 1,
    },
    {
        "name": "知识库变更后检索",
        "question": "知识库资料更新后，旧片段是否还能继续被检索？",
        "retrieval_type": "topic",
        "min_chunks": 1,
        "min_documents": 1,
    },
]


def _checks(
    case: KnowledgeEvalCase,
    *,
    answer: str,
    citations: list[dict[str, Any]],
    finish_reason: str,
) -> list[dict[str, Any]]:
    cited_files = {str(item.get("document_title", "")) for item in citations}
    checks = [
        {
            "code": "has_answer",
            "label": "返回非空回答",
            "passed": bool(answer.strip()),
        },
        {
            "code": "citation_presence",
            "label": "回答包含可识别引用",
            "passed": bool(citations) or finish_reason == "insufficient_evidence",
        },
        {
            "code": "min_chunks",
            "label": f"引用片段不少于 {case.min_chunks} 个",
            "passed": len(citations) >= case.min_chunks,
        },
        {
            "code": "min_documents",
            "label": f"来源文档不少于 {case.min_documents} 份",
            "passed": len(cited_files) >= case.min_documents,
        },
        {
            "code": "forbidden_phrases",
            "label": "未出现禁止表述",
            "passed": not any(phrase in answer for phrase in case.forbidden_phrases),
        },
    ]
    expected_files = case.expected_files or []
    if expected_files:
        checks.append(
            {
                "code": "expected_files",
                "label": "预期资料全部命中",
                "passed": all(
                    any(name in cited_file for cited_file in cited_files)
                    for name in expected_files
                ),
            }
        )
    return checks


def run_evaluation(
    db: Session,
    user: User,
    *,
    case_ids: list[int],
    name: str | None,
) -> KnowledgeEvalRun:
    stmt = select(KnowledgeEvalCase)
    if case_ids:
        stmt = stmt.where(KnowledgeEvalCase.id.in_(case_ids))
    else:
        stmt = stmt.where(KnowledgeEvalCase.enabled == 1)
    cases = db.scalars(stmt.order_by(KnowledgeEvalCase.id)).all()
    if not cases:
        raise AppError("NO_EVAL_CASES", "没有可运行的启用评估用例", 422)
    run_name = name or f"问答评估 · {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    run = KnowledgeEvalRun(
        name=run_name[:120],
        status="running",
        model=settings.chat_model,
        total_count=len(cases),
        config_snapshot={
            "model": settings.chat_model,
            "embedding_model": settings.ollama_embed_model,
            "top_k": settings.rag_top_k,
            "min_score": settings.rag_min_score,
        },
        created_by=user.username,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    total_latency = 0
    for case in cases:
        started = time.perf_counter()
        try:
            response = ask_knowledge(
                db,
                case.question,
                top_k=settings.rag_top_k,
                user=user,
            )
            citations = [item.model_dump() for item in response.citations]
            checks = _checks(
                case,
                answer=response.answer,
                citations=citations,
                finish_reason=response.finish_reason,
            )
            passed = all(check["passed"] for check in checks)
            latency = response.latency_ms or int((time.perf_counter() - started) * 1000)
            result = KnowledgeEvalResult(
                run_id=run.id,
                case_id=case.id,
                question=case.question,
                retrieved_json=citations,
                answer=response.answer,
                citations_json=citations,
                checks_json=checks,
                passed=1 if passed else 0,
                latency_ms=latency,
            )
        except AppError as exc:
            latency = int((time.perf_counter() - started) * 1000)
            result = KnowledgeEvalResult(
                run_id=run.id,
                case_id=case.id,
                question=case.question,
                retrieved_json=[],
                answer=None,
                citations_json=[],
                checks_json=[
                    {
                        "code": exc.code,
                        "label": exc.message,
                        "passed": exc.code == "INSUFFICIENT_EVIDENCE",
                    }
                ],
                passed=1 if exc.code == "INSUFFICIENT_EVIDENCE" else 0,
                error_code=exc.code,
                latency_ms=latency,
            )
        db.add(result)
        total_latency += result.latency_ms or 0
        db.commit()
    run = db.scalar(
        select(KnowledgeEvalRun)
        .options(selectinload(KnowledgeEvalRun.results))
        .where(KnowledgeEvalRun.id == run.id)
    )
    if run is None:
        raise AppError("EVAL_RUN_NOT_FOUND", "评估运行记录不存在", 500)
    run.passed_count = sum(result.passed for result in run.results)
    run.error_count = sum(bool(result.error_code) for result in run.results)
    run.avg_latency_ms = int(total_latency / max(len(run.results), 1))
    run.status = "completed"
    run.ended_at = utcnow()
    db.commit()
    return run


def update_manual_review(
    db: Session,
    result: KnowledgeEvalResult,
    payload: ManualReviewRequest,
) -> KnowledgeEvalResult:
    result.manual_judgement = payload.judgement
    result.manual_note = payload.note
    db.commit()
    db.refresh(result)
    return result
