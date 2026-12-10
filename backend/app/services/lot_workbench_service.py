"""采收批次全流程工作台数据聚合。

业务人员应当从“一个批次”看到完整质量证据，而不是在用药、检测、
处置和放行页面之间来回拼接。本服务只负责聚合已存在的数据，不改变
核查、放行和权限判断本身的业务规则。
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.business import (
    Certificate,
    CheckRun,
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    LotStatusLog,
    PesticideRegistration,
    Plot,
    ResidueTest,
    ResidueTestReport,
    ShipmentRecord,
    Site,
    SprayEvent,
)
from app.models.system import User
from app.schemas.business import (
    CertificateOut,
    CheckRunOut,
    CorrectiveTaskOut,
    HarvestLotOut,
    LotCycleContext,
    LotStatusLogOut,
    LotWorkbenchOut,
    LotWorkbenchSummary,
    RegistrationOut,
    ResidueTestOut,
    ResidueTestReportOut,
    SprayEventOut,
    SprayItemOut,
)
from app.services.lot_service import lot_to_out
from app.services.shipment_service import certificate_quantity
from app.services.residue_test_service import report_out


def _cycle_context(db: Session, lot: HarvestLot) -> LotCycleContext:
    cycle = db.get(CropCycle, lot.crop_cycle_id)
    if cycle is None:
        raise RuntimeError("批次关联的种植茬口不存在")
    plot = db.get(Plot, cycle.plot_id)
    site = db.get(Site, plot.base_id) if plot else None
    return LotCycleContext(
        id=cycle.id,
        plot_id=cycle.plot_id,
        crop_code=cycle.crop_code,
        crop_name=cycle.crop_name,
        crop_category=cycle.crop_category,
        variety=cycle.variety,
        season=cycle.season,
        plant_date=cycle.plant_date,
        planned_harvest_date=cycle.planned_harvest_date,
        plot_code=plot.plot_code if plot else None,
        plot_name=plot.name if plot else None,
        base_code=site.base_code if site else None,
        base_name=site.base_name if site else None,
    )


def _next_action(
    lot: HarvestLot,
    latest_check: CheckRun | None,
    *,
    open_tasks: int,
    certificate: Certificate | None,
) -> str:
    if lot.status in {"cancelled", "closed"}:
        return "流程已结束，无需继续操作"
    if latest_check is None:
        return "执行自动核查"
    if latest_check.gate_status != "allowed":
        return "处理核查问题后重新核查"
    if open_tasks:
        return f"关闭剩余 {open_tasks} 个处置任务"
    if lot.status == "suspended":
        return "重新核查并恢复放行"
    if lot.status == "pending_release":
        return "由 QC 核对证据并签字放行"
    if lot.status == "released" and certificate is None:
        return "签发批次合格证"
    if certificate is not None:
        return "放行与开证已完成"
    return "核对当前批次信息"


def build_lot_workbench(db: Session, lot: HarvestLot, _user: User) -> LotWorkbenchOut:
    """组装一个批次的全流程视图。调用方必须先完成批次数据范围校验。"""
    lot_out = lot_to_out(db, lot)
    cycle = _cycle_context(db, lot)

    sprays = db.scalars(
        select(SprayEvent)
        .where(SprayEvent.crop_cycle_id == lot.crop_cycle_id)
        .options(selectinload(SprayEvent.items))
        .order_by(SprayEvent.spray_date.desc(), SprayEvent.id.desc())
    ).all()
    reg_ids = {item.reg_snapshot_id for event in sprays for item in event.items if item.reg_snapshot_id}
    reg_nos = {
        item.reg_no_confirmed
        for event in sprays
        for item in event.items
        if item.reg_no_confirmed
    }
    registration_filters = []
    if reg_ids:
        registration_filters.append(PesticideRegistration.id.in_(reg_ids))
    if reg_nos:
        registration_filters.append(PesticideRegistration.registration_no.in_(reg_nos))
    registrations = (
        db.scalars(
            select(PesticideRegistration)
            .where(or_(*registration_filters))
            .order_by(
                PesticideRegistration.registration_no,
                PesticideRegistration.effective_from.desc(),
            )
        ).all()
        if registration_filters
        else []
    )

    tests = db.scalars(
        select(ResidueTest)
        .where(ResidueTest.lot_id == lot.id)
        .order_by(ResidueTest.tested_at.desc(), ResidueTest.id.desc())
    ).all()
    test_reports = db.scalars(
        select(ResidueTestReport)
        .where(ResidueTestReport.lot_id == lot.id)
        .options(selectinload(ResidueTestReport.items))
        .order_by(ResidueTestReport.reported_at.desc(), ResidueTestReport.id.desc())
    ).all()
    tasks = db.scalars(
        select(CorrectiveTask)
        .where(CorrectiveTask.lot_id == lot.id)
        .order_by(CorrectiveTask.id.desc())
    ).all()
    checks = db.scalars(
        select(CheckRun)
        .where(CheckRun.lot_id == lot.id)
        .order_by(CheckRun.id.desc())
    ).all()
    certificates = db.scalars(
        select(Certificate)
        .where(Certificate.lot_id == lot.id)
        .order_by(Certificate.id.desc())
    ).all()
    status_logs = db.scalars(
        select(LotStatusLog)
        .where(LotStatusLog.lot_id == lot.id)
        .order_by(LotStatusLog.id.desc())
    ).all()

    latest_check = checks[0] if checks else None
    issued_certificate = next(
        (item for item in certificates if item.status == "issued"),
        None,
    )
    open_tasks = sum(item.status in {"open", "in_progress", "submitted"} for item in tasks)
    failed_tests = sum(item.passed != 1 for item in tests)
    shipment_rows = db.scalars(
        select(ShipmentRecord)
        .where(ShipmentRecord.lot_id == lot.id)
        .order_by(ShipmentRecord.id.desc())
    ).all()
    active_shipments = [row for row in shipment_rows if row.status == "shipped"]
    shipped = sum((row.quantity for row in active_shipments), Decimal("0"))
    certificate_total = (
        certificate_quantity(issued_certificate, lot) if issued_certificate else lot.quantity
    )
    remaining = (
        certificate_total - shipped if certificate_total is not None else None
    )
    summary = LotWorkbenchSummary(
        spray_count=len(sprays),
        test_count=len(tests),
        failed_test_count=failed_tests,
        test_report_count=len(test_reports),
        pending_test_report_count=sum(
            item.status == "pending_review" for item in test_reports
        ),
        approved_test_report_count=sum(
            item.status == "approved" for item in test_reports
        ),
        open_task_count=open_tasks,
        certificate_no=issued_certificate.cert_no if issued_certificate else None,
        latest_check_status=latest_check.gate_status if latest_check else None,
        next_action=_next_action(
            lot,
            latest_check,
            open_tasks=open_tasks,
            certificate=issued_certificate,
        ),
        certificate_quantity=certificate_total,
        shipped_quantity=shipped,
        remaining_quantity=remaining,
        shipment_count=len(active_shipments),
        consignee_count=len({row.consignee_name for row in active_shipments}),
    )

    return LotWorkbenchOut(
        lot=lot_out,
        cycle=cycle,
        sprays=[
            SprayEventOut(
                id=event.id,
                crop_cycle_id=event.crop_cycle_id,
                spray_date=event.spray_date,
                raw_text=event.raw_text,
                operator=event.operator,
                status=event.status,
                created_at=event.created_at,
                items=[SprayItemOut.model_validate(item) for item in event.items],
            )
            for event in sprays
        ],
        registrations=[RegistrationOut.model_validate(item) for item in registrations],
        tests=[ResidueTestOut.model_validate(item) for item in tests],
        test_reports=[report_out(item) for item in test_reports],
        corrective_tasks=[CorrectiveTaskOut.model_validate(item) for item in tasks],
        check_history=[CheckRunOut.model_validate(item) for item in checks],
        certificates=[CertificateOut.model_validate(item) for item in certificates],
        status_logs=[LotStatusLogOut.model_validate(item) for item in status_logs],
        summary=summary,
    )


__all__ = ["build_lot_workbench"]
