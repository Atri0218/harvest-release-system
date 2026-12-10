from datetime import date
import mimetypes
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.models.system import User
from app.schemas.business import (
    CheckRunOut,
    CertificateEvaluateResponse,
    CertificateOut,
    CorrectiveTaskClose,
    CorrectiveTaskCreate,
    CorrectiveTaskOut,
    CorrectiveTaskReview,
    CorrectiveTaskStart,
    CorrectiveTaskSubmit,
    HarvestLotCreate,
    HarvestLotFromForecastCreate,
    HarvestLotOut,
    LotWorkbenchOut,
    HarvestLotUpdate,
    LotDecisionRequest,
    ResidueTestCreate,
    ResidueTestOut,
    ResidueTestReportCreate,
    ResidueTestReportOut,
    ResidueTestReportReview,
)
from app.core.exceptions import AppError
from app.schemas.common import MessageResponse, Page
from app.schemas.harvest_window import HarvestWindowOut
from app.services.harvest_window_service import build_harvest_window
from app.services.lot_service import (
    create_lot,
    decision_lot,
    delete_lot,
    get_lot_or_404,
    list_lots,
    lot_to_out,
    run_check,
    update_lot,
)
from app.services.lot_workbench_service import build_lot_workbench
from app.services.release_service import (
    close_corrective_task,
    create_corrective_task,
    evaluate_certificate,
    issue_certificate,
    list_corrective_tasks,
    list_residue_tests,
    review_corrective_task,
    start_corrective_task,
    submit_corrective_task,
)
from app.services.residue_test_service import (
    attachment_path,
    create_report,
    get_report,
    list_reports,
    review_report,
)
from app.agents.tools import create_harvest_lot_from_forecast


router = APIRouter(prefix="/lots", tags=["采收批次"])


def _get_task_or_404(db: Session, lot_id: int, task_id: int, user: User):
    from app.models.business import CorrectiveTask

    get_lot_or_404(db, lot_id, user)
    task = db.get(CorrectiveTask, task_id)
    if task is None or task.lot_id != lot_id:
        raise AppError("TASK_NOT_FOUND", "处置任务不存在", 404)
    return task


@router.get("", response_model=Page[HarvestLotOut])
def get_lots(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = None,
    base_id: int | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[HarvestLotOut]:
    items, total = list_lots(
        db,
        user,
        page=page,
        page_size=page_size,
        status=status,
        base_id=base_id,
        start_date=start_date,
        end_date=end_date,
    )
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get("/harvest-window", response_model=HarvestWindowOut)
def get_harvest_window(
    base_id: int | None = None,
    status: str | None = None,
    horizon_days: int = Query(default=30, ge=0, le=180),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> HarvestWindowOut:
    """地块最早可采日清单。

    必须注册在 /{lot_id} 之前：FastAPI 按声明顺序匹配，
    放在后面 "harvest-window" 会被当作批次 ID 解析成 422。
    """
    return build_harvest_window(
        db,
        user,
        base_id=base_id,
        status_filter=status,
        horizon_days=horizon_days,
    )


@router.post("", response_model=HarvestLotOut)
def post_lot(
    payload: HarvestLotCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc", "operator")),
) -> HarvestLotOut:
    return create_lot(db, payload, user)


@router.post("/from-forecast")
def post_lot_from_forecast(
    payload: HarvestLotFromForecastCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("operator")),
) -> dict:
    return create_harvest_lot_from_forecast(db, user, payload.model_dump(mode="python"))


@router.get("/{lot_id}", response_model=HarvestLotOut)
def get_lot(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> HarvestLotOut:
    return lot_to_out(db, get_lot_or_404(db, lot_id, user))


@router.get("/{lot_id}/workbench", response_model=LotWorkbenchOut)
def get_lot_workbench(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> LotWorkbenchOut:
    lot = get_lot_or_404(db, lot_id, user)
    return build_lot_workbench(db, lot, user)


@router.patch("/{lot_id}", response_model=HarvestLotOut)
def patch_lot(
    lot_id: int,
    payload: HarvestLotUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc", "operator")),
) -> HarvestLotOut:
    return update_lot(db, get_lot_or_404(db, lot_id, user), payload, user)


@router.delete("/{lot_id}", response_model=MessageResponse)
def remove_lot(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
) -> MessageResponse:
    delete_lot(db, get_lot_or_404(db, lot_id, user), user)
    return MessageResponse(message="批次已删除")


@router.post("/{lot_id}/checks", response_model=CheckRunOut)
def post_check(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc")),
) -> CheckRunOut:
    return run_check(db, get_lot_or_404(db, lot_id, user), user)


@router.post("/{lot_id}/decisions", response_model=HarvestLotOut)
def post_decision(
    lot_id: int,
    payload: LotDecisionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> HarvestLotOut:
    return decision_lot(db, get_lot_or_404(db, lot_id, user), payload, user)


@router.get("/{lot_id}/tests", response_model=list[ResidueTestOut])
def get_tests(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[ResidueTestOut]:
    get_lot_or_404(db, lot_id, user)
    return list_residue_tests(db, lot_id)


@router.post("/{lot_id}/tests", response_model=ResidueTestOut)
def post_test(
    lot_id: int,
    payload: ResidueTestCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc", "data_steward")),
) -> ResidueTestOut:
    _ = (lot_id, payload, db, user)
    raise AppError(
        "TEST_REPORT_REQUIRED",
        "单条检测记录入口已停用，请使用检测报告提交样品、项目和原始附件，再由 QC 复核",
        410,
    )


@router.get("/{lot_id}/test-reports", response_model=list[ResidueTestReportOut])
def get_test_reports(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[ResidueTestReportOut]:
    get_lot_or_404(db, lot_id, user)
    return list_reports(db, lot_id)


@router.post("/{lot_id}/test-reports", response_model=ResidueTestReportOut)
async def post_test_report(
    lot_id: int,
    metadata: str = Form(description="检测报告及项目明细 JSON"),
    file: UploadFile = File(description="原始检测报告附件"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> ResidueTestReportOut:
    try:
        payload = ResidueTestReportCreate.model_validate_json(metadata)
    except ValidationError as exc:
        raise AppError(
            "TEST_REPORT_INVALID",
            "检测报告参数不正确",
            422,
            {"errors": exc.errors()[:8]},
        ) from exc
    content = await file.read()
    return create_report(
        db,
        get_lot_or_404(db, lot_id, user),
        payload,
        user,
        attachment_filename=file.filename or "检测报告",
        attachment_content=content,
    )


@router.post(
    "/{lot_id}/test-reports/{report_id}/review",
    response_model=ResidueTestReportOut,
)
def post_test_report_review(
    lot_id: int,
    report_id: int,
    payload: ResidueTestReportReview,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("qc")),
) -> ResidueTestReportOut:
    lot = get_lot_or_404(db, lot_id, user)
    report = get_report(db, lot_id, report_id, for_update=True)
    return review_report(db, lot, report, payload, user)


@router.get("/{lot_id}/test-reports/{report_id}/attachment")
def get_test_report_attachment(
    lot_id: int,
    report_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FileResponse:
    get_lot_or_404(db, lot_id, user)
    report = get_report(db, lot_id, report_id)
    if not report.attachment_path:
        raise AppError("TEST_REPORT_ATTACHMENT_MISSING", "该报告没有原始附件", 404)
    path = attachment_path(report.attachment_path)
    if not path.is_file():
        raise AppError("TEST_REPORT_ATTACHMENT_MISSING", "原始附件文件不存在", 404)
    filename = Path(report.attachment_name or path.name).name
    return FileResponse(
        path,
        media_type=mimetypes.guess_type(filename)[0] or "application/octet-stream",
        filename=filename,
    )


@router.get("/{lot_id}/corrective-tasks", response_model=list[CorrectiveTaskOut])
def get_tasks(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[CorrectiveTaskOut]:
    get_lot_or_404(db, lot_id, user)
    return list_corrective_tasks(db, lot_id)


@router.post("/{lot_id}/corrective-tasks", response_model=CorrectiveTaskOut)
def post_task(
    lot_id: int,
    payload: CorrectiveTaskCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc", "operator")),
) -> CorrectiveTaskOut:
    return create_corrective_task(db, get_lot_or_404(db, lot_id, user), payload, user)


@router.patch("/{lot_id}/corrective-tasks/{task_id}/close", response_model=CorrectiveTaskOut)
def patch_task_close(
    lot_id: int,
    task_id: int,
    payload: CorrectiveTaskClose,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("qc")),
) -> CorrectiveTaskOut:
    return close_corrective_task(
        db,
        _get_task_or_404(db, lot_id, task_id, user),
        payload,
        user,
    )


@router.post(
    "/{lot_id}/corrective-tasks/{task_id}/start",
    response_model=CorrectiveTaskOut,
)
def post_task_start(
    lot_id: int,
    task_id: int,
    payload: CorrectiveTaskStart,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> CorrectiveTaskOut:
    return start_corrective_task(
        db,
        _get_task_or_404(db, lot_id, task_id, user),
        payload,
        user,
    )


@router.post(
    "/{lot_id}/corrective-tasks/{task_id}/submit",
    response_model=CorrectiveTaskOut,
)
def post_task_submit(
    lot_id: int,
    task_id: int,
    payload: CorrectiveTaskSubmit,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "data_steward")),
) -> CorrectiveTaskOut:
    return submit_corrective_task(
        db,
        _get_task_or_404(db, lot_id, task_id, user),
        payload,
        user,
    )


@router.post(
    "/{lot_id}/corrective-tasks/{task_id}/review",
    response_model=CorrectiveTaskOut,
)
def post_task_review(
    lot_id: int,
    task_id: int,
    payload: CorrectiveTaskReview,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("qc")),
) -> CorrectiveTaskOut:
    return review_corrective_task(
        db,
        _get_task_or_404(db, lot_id, task_id, user),
        payload,
        user,
    )


@router.post("/{lot_id}/certificate/evaluate", response_model=CertificateEvaluateResponse)
def post_certificate_evaluate(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "qc")),
) -> CertificateEvaluateResponse:
    return evaluate_certificate(db, get_lot_or_404(db, lot_id, user))


@router.post("/{lot_id}/certificate/issue", response_model=CertificateOut)
def post_certificate_issue(
    lot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("qc")),
) -> CertificateOut:
    return issue_certificate(db, get_lot_or_404(db, lot_id, user), user)
