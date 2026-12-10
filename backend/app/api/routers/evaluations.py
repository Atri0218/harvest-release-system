from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models.knowledge import KnowledgeEvalCase, KnowledgeEvalResult, KnowledgeEvalRun
from app.models.system import User
from app.schemas.common import MessageResponse, Page
from app.schemas.knowledge import (
    EvalCaseCreate,
    EvalCaseOut,
    EvalCaseUpdate,
    EvalResultOut,
    EvalRunOut,
    EvalRunRequest,
    ManualReviewRequest,
)
from app.services.evaluation_service import (
    DEFAULT_EVAL_CASES,
    run_evaluation,
    update_manual_review,
)


router = APIRouter(prefix="/evaluations", tags=["问答评估"])


@router.get("/cases", response_model=Page[EvalCaseOut])
def get_cases(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Page[EvalCaseOut]:
    rows = db.scalars(
        select(KnowledgeEvalCase)
        .order_by(KnowledgeEvalCase.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    total = len(db.scalars(select(KnowledgeEvalCase.id)).all())
    return Page(
        items=[EvalCaseOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/cases", response_model=EvalCaseOut)
def create_case(
    payload: EvalCaseCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> EvalCaseOut:
    values = payload.model_dump(mode="json")
    values["enabled"] = 1 if payload.enabled else 0
    row = KnowledgeEvalCase(**values, created_by=user.username)
    db.add(row)
    db.commit()
    db.refresh(row)
    return EvalCaseOut.model_validate(row)


@router.put("/cases/{case_id}", response_model=EvalCaseOut)
def update_case(
    case_id: int,
    payload: EvalCaseUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "data_steward")),
) -> EvalCaseOut:
    row = db.get(KnowledgeEvalCase, case_id)
    if row is None:
        raise AppError("EVAL_CASE_NOT_FOUND", "评估用例不存在", 404)
    values = payload.model_dump(mode="json")
    values["enabled"] = 1 if payload.enabled else 0
    for key, value in values.items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return EvalCaseOut.model_validate(row)


@router.delete("/cases/{case_id}", response_model=MessageResponse)
def delete_case(
    case_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "data_steward")),
) -> MessageResponse:
    row = db.get(KnowledgeEvalCase, case_id)
    if row is None:
        raise AppError("EVAL_CASE_NOT_FOUND", "评估用例不存在", 404)
    db.delete(row)
    db.commit()
    return MessageResponse(message="评估用例已删除")


@router.post("/cases/import-defaults", response_model=MessageResponse)
def import_defaults(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> MessageResponse:
    existing_names = set(db.scalars(select(KnowledgeEvalCase.name)).all())
    created = 0
    for item in DEFAULT_EVAL_CASES:
        if item["name"] in existing_names:
            continue
        db.add(
            KnowledgeEvalCase(
                **item,
                enabled=1,
                created_by=user.username,
            )
        )
        created += 1
    db.commit()
    return MessageResponse(message=f"已导入 {created} 条示例评估用例")


@router.post("/runs", response_model=EvalRunOut)
def post_run(
    payload: EvalRunRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc", "data_steward")),
) -> EvalRunOut:
    run = run_evaluation(
        db,
        user,
        case_ids=payload.case_ids,
        name=payload.name,
    )
    return EvalRunOut.model_validate(run)


@router.get("/runs", response_model=Page[EvalRunOut])
def get_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> Page[EvalRunOut]:
    rows = db.scalars(
        select(KnowledgeEvalRun)
        .options(selectinload(KnowledgeEvalRun.results))
        .order_by(KnowledgeEvalRun.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    total = len(db.scalars(select(KnowledgeEvalRun.id)).all())
    return Page(
        items=[EvalRunOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/runs/{run_id}", response_model=EvalRunOut)
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> EvalRunOut:
    row = db.scalar(
        select(KnowledgeEvalRun)
        .options(selectinload(KnowledgeEvalRun.results))
        .where(KnowledgeEvalRun.id == run_id)
    )
    if row is None:
        raise AppError("EVAL_RUN_NOT_FOUND", "评估运行记录不存在", 404)
    return EvalRunOut.model_validate(row)


@router.patch("/results/{result_id}/review", response_model=EvalResultOut)
def review_result(
    result_id: int,
    payload: ManualReviewRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin", "qc", "data_steward")),
) -> EvalResultOut:
    result = db.get(KnowledgeEvalResult, result_id)
    if result is None:
        raise AppError("EVAL_RESULT_NOT_FOUND", "评估结果不存在", 404)
    return EvalResultOut.model_validate(update_manual_review(db, result, payload))
