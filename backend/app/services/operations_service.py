import csv
import io
from datetime import date, timedelta
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.business import (
    Alert,
    AuditLog,
    Certificate,
    CheckRun,
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    PesticideRegistration,
    Plot,
    ResidueTest,
    Site,
)
from app.models.knowledge import KnowledgeDocument
from app.models.system import User
from app.models.mixins import utcnow
from app.schemas.operations import WeeklyReport
from app.services.audit_service import write_audit


def _base_filter(stmt, user: User):
    if user.role != "admin":
        return stmt.where(Plot.base_id == user.base_id)
    return stmt


def sync_alerts(db: Session) -> None:
    today = date.today()
    changed = False
    tasks = db.execute(
        select(CorrectiveTask, HarvestLot, CropCycle, Plot)
        .join(HarvestLot, HarvestLot.id == CorrectiveTask.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(
            CorrectiveTask.status.in_(["open", "in_progress", "submitted"]),
            CorrectiveTask.due_date.is_not(None),
            CorrectiveTask.due_date < today,
        )
    ).all()
    for task, lot, _, plot in tasks:
        key = f"task_overdue:{task.id}:{today.isoformat()}"
        if not db.scalar(select(Alert.id).where(Alert.dedupe_key == key)):
            db.add(
                Alert(
                    base_id=plot.base_id,
                    alert_type="corrective_task_overdue",
                    severity="critical",
                    title=f"处置任务已逾期：{lot.lot_no}",
                    message=f"{task.issue_code} 处置任务已于 {task.due_date} 到期。",
                    entity_type="corrective_task",
                    entity_id=str(task.id),
                    dedupe_key=key,
                )
            )
            changed = True
    registrations = db.scalars(
        select(PesticideRegistration).where(
            PesticideRegistration.revoked_at.is_not(None)
            | (
                PesticideRegistration.effective_to.is_not(None)
                & (PesticideRegistration.effective_to < today)
            )
        )
    ).all()
    for registration in registrations:
        key = f"registration_invalid:{registration.id}:{today.isoformat()}"
        if not db.scalar(select(Alert.id).where(Alert.dedupe_key == key)):
            db.add(
                Alert(
                    base_id=None,
                    alert_type="registration_invalid",
                    severity="critical",
                    title=f"登记证版本失效：{registration.registration_no}",
                    message=f"{registration.pesticide_name} {registration.label_version} 已撤销或失效。",
                    entity_type="pesticide_registration",
                    entity_id=str(registration.id),
                    dedupe_key=key,
                )
            )
            changed = True
    failed_docs = db.scalars(
        select(KnowledgeDocument).where(KnowledgeDocument.status == "failed")
    ).all()
    for document in failed_docs:
        key = f"document_failed:{document.id}:{today.isoformat()}"
        if not db.scalar(select(Alert.id).where(Alert.dedupe_key == key)):
            db.add(
                Alert(
                    base_id=document.base_id,
                    alert_type="document_processing_failed",
                    severity="warning",
                    title=f"知识文档处理失败：{document.filename}",
                    message=document.failed_reason or "文档解析或索引失败。",
                    entity_type="knowledge_document",
                    entity_id=str(document.id),
                    dedupe_key=key,
                )
            )
            changed = True
    if changed:
        db.commit()


def resolve_alert(db: Session, alert: Alert, user: User) -> Alert:
    alert.status = "resolved"
    alert.resolved_by = user.username
    alert.resolved_at = utcnow()
    write_audit(
        db,
        user,
        action="resolve_alert",
        entity_type="alert",
        entity_id=alert.id,
    )
    db.commit()
    db.refresh(alert)
    return alert


def weekly_report(
    db: Session,
    user: User,
    *,
    period_start: date | None,
    period_end: date | None,
) -> WeeklyReport:
    end = period_end or date.today()
    start = period_start or (end - timedelta(days=end.weekday()))
    lot_base = (
        select(func.count(HarvestLot.id))
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    if user.role != "admin":
        lot_base = lot_base.where(Plot.base_id == user.base_id)
    lots_created = int(
        db.scalar(
            lot_base.where(
                HarvestLot.created_at >= start,
                HarvestLot.created_at < end + timedelta(days=1),
            )
        )
        or 0
    )
    released_stmt = (
        select(func.count(HarvestLot.id))
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(
            HarvestLot.status.in_(["released", "harvested", "closed"]),
            HarvestLot.released_at >= start,
            HarvestLot.released_at < end + timedelta(days=1),
        )
    )
    if user.role != "admin":
        released_stmt = released_stmt.where(Plot.base_id == user.base_id)
    lots_released = int(db.scalar(released_stmt) or 0)
    checks_stmt = (
        select(func.count(CheckRun.id))
        .join(HarvestLot, HarvestLot.id == CheckRun.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(
            CheckRun.gate_status == "blocked",
            CheckRun.created_at >= start,
            CheckRun.created_at < end + timedelta(days=1),
        )
    )
    if user.role != "admin":
        checks_stmt = checks_stmt.where(Plot.base_id == user.base_id)
    blocked_checks = int(db.scalar(checks_stmt) or 0)
    tests_stmt = (
        select(func.count(ResidueTest.id))
        .join(HarvestLot, HarvestLot.id == ResidueTest.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(
            ResidueTest.created_at >= start,
            ResidueTest.created_at < end + timedelta(days=1),
        )
    )
    failed_stmt = tests_stmt.where(ResidueTest.passed != 1)
    if user.role != "admin":
        tests_stmt = tests_stmt.where(Plot.base_id == user.base_id)
        failed_stmt = failed_stmt.where(Plot.base_id == user.base_id)
    tests_total = int(db.scalar(tests_stmt) or 0)
    tests_failed = int(db.scalar(failed_stmt) or 0)
    cert_stmt = (
        select(func.count(Certificate.id))
        .join(HarvestLot, HarvestLot.id == Certificate.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(
            Certificate.status == "issued",
            Certificate.issued_at >= start,
            Certificate.issued_at < end + timedelta(days=1),
        )
    )
    if user.role != "admin":
        cert_stmt = cert_stmt.where(Plot.base_id == user.base_id)
    certificates_issued = int(db.scalar(cert_stmt) or 0)
    task_stmt = (
        select(func.count(CorrectiveTask.id))
        .join(HarvestLot, HarvestLot.id == CorrectiveTask.lot_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(CorrectiveTask.status.in_(["open", "in_progress", "submitted"]))
    )
    overdue_stmt = task_stmt.where(
        CorrectiveTask.due_date.is_not(None),
        CorrectiveTask.due_date < end,
    )
    if user.role != "admin":
        task_stmt = task_stmt.where(Plot.base_id == user.base_id)
        overdue_stmt = overdue_stmt.where(Plot.base_id == user.base_id)
    open_tasks = int(db.scalar(task_stmt) or 0)
    overdue_tasks = int(db.scalar(overdue_stmt) or 0)
    ready_documents = int(
        db.scalar(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.status == "ready"
            )
        )
        or 0
    )
    alert_stmt = select(func.count(Alert.id)).where(Alert.status == "open")
    if user.role != "admin":
        alert_stmt = alert_stmt.where(
            (Alert.base_id.is_(None)) | (Alert.base_id == user.base_id)
        )
    open_alerts = int(db.scalar(alert_stmt) or 0)
    completion_rate = (lots_released / lots_created * 100) if lots_created else 100.0
    return WeeklyReport(
        period_start=start,
        period_end=end,
        lots_created=lots_created,
        lots_released=lots_released,
        blocked_checks=blocked_checks,
        tests_total=tests_total,
        tests_failed=tests_failed,
        certificates_issued=certificates_issued,
        open_tasks=open_tasks,
        overdue_tasks=overdue_tasks,
        ready_documents=ready_documents,
        open_alerts=open_alerts,
        completion_rate=round(min(completion_rate, 100.0), 1),
    )


def _csv(headers: list[str], rows: list[list[Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows(rows)
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def export_csv(db: Session, user: User, kind: str) -> tuple[bytes, str]:
    if kind == "lots":
        rows = db.execute(
            _base_filter(
                select(HarvestLot, CropCycle, Plot, Site)
                .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
                .join(Plot, Plot.id == CropCycle.plot_id)
                .join(Site, Site.id == Plot.base_id),
                user,
            ).order_by(HarvestLot.id.desc())
        ).all()
        data = [
            [
                lot.lot_no,
                site.base_name,
                plot.plot_code,
                cycle.crop_name,
                lot.planned_harvest_date,
                lot.status,
                lot.release_by,
                lot.released_at,
            ]
            for lot, cycle, plot, site in rows
        ]
        return (
            _csv(
                [
                    "批次号",
                    "基地",
                    "地块",
                    "作物",
                    "计划采收日",
                    "状态",
                    "放行人",
                    "放行时间",
                ],
                data,
            ),
            "harvest_lots.csv",
        )
    if kind == "tasks":
        rows = db.execute(
            _base_filter(
                select(CorrectiveTask, HarvestLot)
                .join(HarvestLot, HarvestLot.id == CorrectiveTask.lot_id)
                .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
                .join(Plot, Plot.id == CropCycle.plot_id),
                user,
            ).order_by(CorrectiveTask.id.desc())
        ).all()
        return (
            _csv(
                ["ID", "批次号", "问题码", "处置方式", "状态", "期限", "说明"],
                [
                    [
                        task.id,
                        lot.lot_no,
                        task.issue_code,
                        task.disposition_type,
                        task.status,
                        task.due_date,
                        task.description,
                    ]
                    for task, lot in rows
                ],
            ),
            "corrective_tasks.csv",
        )
    if kind == "tests":
        rows = db.execute(
            _base_filter(
                select(ResidueTest, HarvestLot)
                .join(HarvestLot, HarvestLot.id == ResidueTest.lot_id)
                .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
                .join(Plot, Plot.id == CropCycle.plot_id),
                user,
            ).order_by(ResidueTest.id.desc())
        ).all()
        return (
            _csv(
                ["批次号", "项目", "结果", "限量", "单位", "结论", "报告号", "检测日期"],
                [
                    [
                        lot.lot_no,
                        test.item,
                        test.result,
                        test.limit_value,
                        test.unit,
                        "合格" if test.passed == 1 else "不合格",
                        test.report_no,
                        test.tested_at,
                    ]
                    for test, lot in rows
                ],
            ),
            "residue_tests.csv",
        )
    if kind == "certificates":
        rows = db.execute(
            _base_filter(
                select(Certificate, HarvestLot)
                .join(HarvestLot, HarvestLot.id == Certificate.lot_id)
                .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
                .join(Plot, Plot.id == CropCycle.plot_id),
                user,
            ).order_by(Certificate.id.desc())
        ).all()
        return (
            _csv(
                ["合格证号", "批次号", "状态", "签发人", "签发时间"],
                [
                    [
                        certificate.cert_no,
                        lot.lot_no,
                        certificate.status,
                        certificate.issuer,
                        certificate.issued_at,
                    ]
                    for certificate, lot in rows
                ],
            ),
            "certificates.csv",
        )
    if kind == "audit":
        if user.role != "admin":
            raise PermissionError("仅管理员可以导出审计日志")
        logs = db.scalars(select(AuditLog).order_by(AuditLog.id.desc())).all()
        return (
            _csv(
                ["时间", "操作人", "操作", "对象类型", "对象ID", "详情", "Trace"],
                [
                    [
                        log.created_at,
                        log.username,
                        log.action,
                        log.entity_type,
                        log.entity_id,
                        jsonable_encoder(log.detail_json),
                        log.trace_id,
                    ]
                    for log in logs
                ],
            ),
            "audit_logs.csv",
        )
    raise ValueError("不支持的导出类型")
