from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.models.business import (
    Alert,
    AuditLog,
    Certificate,
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    Plot,
    ResidueTest,
    ResidueTestReport,
    ShipmentRecord,
    Site,
)
from app.models.system import User
from app.schemas.common import MessageResponse, Page
from app.schemas.operations import (
    AuditLogRecord,
    AlertRecord,
    CertificateRecord,
    CorrectiveTaskRecord,
    ResidueTestRecord,
    ResidueTestReportRecord,
    WeeklyReport,
)
from app.services.residue_test_service import report_out
from app.services.operations_service import export_csv, resolve_alert, sync_alerts, weekly_report


router = APIRouter(prefix="/operations", tags=["质量记录"])


@router.get("/alerts", response_model=Page[AlertRecord])
def get_alerts(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = "open",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[AlertRecord]:
    sync_alerts(db)
    stmt = select(Alert)
    count_stmt = select(func.count(Alert.id))
    filters = []
    if status:
        filters.append(Alert.status == status)
    if user.role != "admin":
        filters.append((Alert.base_id.is_(None)) | (Alert.base_id == user.base_id))
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    rows = db.scalars(
        stmt.order_by(Alert.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[AlertRecord.model_validate(row) for row in rows],
        total=int(db.scalar(count_stmt) or 0),
        page=page,
        page_size=page_size,
    )


@router.post("/alerts/{alert_id}/resolve", response_model=AlertRecord)
def post_resolve_alert(
    alert_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AlertRecord:
    alert = db.get(Alert, alert_id)
    if alert is None or (
        user.role != "admin"
        and alert.base_id is not None
        and alert.base_id != user.base_id
    ):
        from app.core.exceptions import AppError

        raise AppError("ALERT_NOT_FOUND", "预警不存在", 404)
    return AlertRecord.model_validate(resolve_alert(db, alert, user))


@router.get("/weekly-report", response_model=WeeklyReport)
def get_weekly_report(
    period_start: date | None = None,
    period_end: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> WeeklyReport:
    sync_alerts(db)
    return weekly_report(db, user, period_start=period_start, period_end=period_end)


@router.get("/exports/{kind}")
def get_export(
    kind: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    try:
        content, filename = export_csv(db, user, kind)
    except PermissionError as exc:
        from app.core.exceptions import AppError

        raise AppError("PERMISSION_DENIED", str(exc), 403) from exc
    except ValueError as exc:
        from app.core.exceptions import AppError

        raise AppError("EXPORT_TYPE_INVALID", str(exc), 422) from exc
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/corrective-tasks", response_model=Page[CorrectiveTaskRecord])
def get_corrective_tasks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[CorrectiveTaskRecord]:
    stmt = (
        select(CorrectiveTask, HarvestLot, CropCycle)
        .join(HarvestLot, HarvestLot.id == CorrectiveTask.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    count_stmt = (
        select(func.count(CorrectiveTask.id))
        .join(HarvestLot, HarvestLot.id == CorrectiveTask.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    filters = []
    if status:
        filters.append(CorrectiveTask.status == status)
    if user.role != "admin":
        filters.append(Plot.base_id == user.base_id)
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    rows = db.execute(
        stmt.order_by(CorrectiveTask.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    today = date.today()
    return Page(
        items=[
            CorrectiveTaskRecord(
                id=task.id,
                lot_id=lot.id,
                lot_no=lot.lot_no,
                crop_name=cycle.crop_name,
                check_run_id=task.check_run_id,
                issue_code=task.issue_code,
                disposition_type=task.disposition_type,
                description=task.description,
                assignee_id=task.assignee_id,
                assignee_name=task.assignee_name,
                assignee_role=task.assignee_role,
                due_date=task.due_date,
                status=task.status,
                handling_result=task.handling_result,
                submitted_by=task.submitted_by,
                submitted_at=task.submitted_at,
                reviewed_by=task.reviewed_by,
                reviewed_at=task.reviewed_at,
                review_note=task.review_note,
                overdue=bool(
                    task.due_date
                    and task.due_date < today
                    and task.status in {"open", "in_progress", "submitted"}
                ),
                closed_by=task.closed_by,
                closed_at=task.closed_at,
                created_at=task.created_at,
            )
            for task, lot, cycle in rows
        ],
        total=int(db.scalar(count_stmt) or 0),
        page=page,
        page_size=page_size,
    )


@router.get("/tests", response_model=Page[ResidueTestRecord])
def get_tests(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[ResidueTestRecord]:
    stmt = (
        select(ResidueTest, HarvestLot, CropCycle)
        .join(HarvestLot, HarvestLot.id == ResidueTest.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    count_stmt = (
        select(func.count(ResidueTest.id))
        .join(HarvestLot, HarvestLot.id == ResidueTest.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
        count_stmt = count_stmt.where(Plot.base_id == user.base_id)
    rows = db.execute(
        stmt.order_by(ResidueTest.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[
            ResidueTestRecord(
                id=test.id,
                lot_id=lot.id,
                lot_no=lot.lot_no,
                crop_name=cycle.crop_name,
                tested_at=test.tested_at,
                item=test.item,
                result=test.result,
                limit_value=test.limit_value,
                unit=test.unit,
                passed=test.passed == 1,
                source=test.source,
                report_no=test.report_no,
                created_at=test.created_at,
            )
            for test, lot, cycle in rows
        ],
        total=int(db.scalar(count_stmt) or 0),
        page=page,
        page_size=page_size,
    )


@router.get("/test-reports", response_model=Page[ResidueTestReportRecord])
def get_test_reports(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = None,
    lot_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[ResidueTestReportRecord]:
    stmt = (
        select(ResidueTestReport, HarvestLot, CropCycle, Plot, Site)
        .join(HarvestLot, HarvestLot.id == ResidueTestReport.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
        .options(selectinload(ResidueTestReport.items))
    )
    count_stmt = (
        select(func.count(ResidueTestReport.id))
        .join(HarvestLot, HarvestLot.id == ResidueTestReport.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    filters = []
    if status:
        filters.append(ResidueTestReport.status == status)
    if lot_id:
        filters.append(ResidueTestReport.lot_id == lot_id)
    if user.role != "admin":
        filters.append(Plot.base_id == user.base_id)
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    rows = db.execute(
        stmt.order_by(ResidueTestReport.reported_at.desc(), ResidueTestReport.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = []
    for report, lot, cycle, plot, site in rows:
        payload = report_out(report).model_dump()
        payload.update(
            {
                "lot_no": lot.lot_no,
                "crop_name": cycle.crop_name,
                "plot_code": plot.plot_code,
                "base_name": site.base_name,
            }
        )
        items.append(ResidueTestReportRecord.model_validate(payload))
    return Page(
        items=items,
        total=int(db.scalar(count_stmt) or 0),
        page=page,
        page_size=page_size,
    )


@router.get("/certificates", response_model=Page[CertificateRecord])
def get_certificates(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[CertificateRecord]:
    # 出库量按证聚合一次带出来，避免在循环里逐张证查一遍
    shipped_sub = (
        select(
            ShipmentRecord.certificate_id.label("certificate_id"),
            func.coalesce(func.sum(ShipmentRecord.quantity), 0).label("shipped"),
        )
        .where(ShipmentRecord.status == "shipped")
        .group_by(ShipmentRecord.certificate_id)
        .subquery()
    )
    stmt = (
        select(Certificate, HarvestLot, CropCycle, shipped_sub.c.shipped)
        .join(HarvestLot, HarvestLot.id == Certificate.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .outerjoin(shipped_sub, shipped_sub.c.certificate_id == Certificate.id)
    )
    count_stmt = (
        select(func.count(Certificate.id))
        .join(HarvestLot, HarvestLot.id == Certificate.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    if user.role != "admin":
        stmt = stmt.where(Plot.base_id == user.base_id)
        count_stmt = count_stmt.where(Plot.base_id == user.base_id)
    rows = db.execute(
        stmt.order_by(Certificate.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items: list[CertificateRecord] = []
    for certificate, lot, cycle, shipped_value in rows:
        raw_quantity = (certificate.snapshot_json or {}).get("quantity") or lot.quantity
        try:
            quantity = Decimal(str(raw_quantity)) if raw_quantity not in (None, "") else None
        except InvalidOperation:
            quantity = None
        shipped = Decimal(str(shipped_value or 0))
        items.append(
            CertificateRecord(
                id=certificate.id,
                cert_no=certificate.cert_no,
                lot_id=lot.id,
                lot_no=lot.lot_no,
                crop_name=cycle.crop_name,
                status=certificate.status,
                check_result=certificate.check_result,
                verify_code=certificate.verify_code,
                quantity=(
                    str((certificate.snapshot_json or {}).get("quantity") or lot.quantity or "")
                    or None
                ),
                quantity_unit=(certificate.snapshot_json or {}).get("quantity_unit")
                or lot.quantity_unit,
                shipped_quantity=str(shipped.quantize(Decimal("0.01"))),
                remaining_quantity=(
                    str((quantity - shipped).quantize(Decimal("0.01")))
                    if quantity is not None
                    else None
                ),
                issuer=certificate.issuer,
                issued_at=certificate.issued_at,
                created_at=certificate.created_at,
            )
        )
    return Page(
        items=items,
        total=int(db.scalar(count_stmt) or 0),
        page=page,
        page_size=page_size,
    )


@router.get("/audit-logs", response_model=Page[AuditLogRecord])
def get_audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    action: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> Page[AuditLogRecord]:
    stmt = select(AuditLog)
    count_stmt = select(func.count(AuditLog.id))
    if action:
        stmt = stmt.where(AuditLog.action == action)
        count_stmt = count_stmt.where(AuditLog.action == action)
    rows = db.scalars(
        stmt.order_by(AuditLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[AuditLogRecord.model_validate(row) for row in rows],
        total=int(db.scalar(count_stmt) or 0),
        page=page,
        page_size=page_size,
    )
