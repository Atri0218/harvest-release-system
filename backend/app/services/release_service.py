import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.business import (
    Certificate,
    CheckRun,
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    LotStatusLog,
    Plot,
    ResidueTest,
    ResidueTestReport,
    Site,
)
from app.models.mixins import utcnow
from app.models.system import User
from app.schemas.business import (
    CertificateEvaluateResponse,
    CertificateOut,
    CorrectiveTaskClose,
    CorrectiveTaskCreate,
    CorrectiveTaskOut,
    CorrectiveTaskReview,
    CorrectiveTaskStart,
    CorrectiveTaskSubmit,
    ResidueTestCreate,
    ResidueTestOut,
)
from app.services.audit_service import write_audit
from app.services.residue_test_service import test_evidence


def add_residue_test(
    db: Session,
    lot: HarvestLot,
    payload: ResidueTestCreate,
    user: User,
) -> ResidueTestOut:
    if payload.result is None or payload.limit_value is None or not payload.unit:
        raise AppError(
            "TEST_RESULT_INCOMPLETE",
            "检测结果、限量和单位必须完整",
            422,
        )
    calculated_passed = payload.result <= payload.limit_value
    report = ResidueTestReport(
        lot_id=lot.id,
        report_no=payload.report_no or f"LEGACY-{uuid.uuid4().hex[:12].upper()}",
        lab_name=payload.source or "兼容入口",
        sample_no=f"LEGACY-{uuid.uuid4().hex[:12].upper()}",
        sampled_at=datetime.combine(payload.tested_at, datetime.min.time())
        if payload.tested_at
        else None,
        sampled_by=user.username,
        sample_location="未填写",
        sampling_method="未填写",
        source_type="lab",
        status="pending_review",
        submitted_by=user.username,
        submitted_at=utcnow(),
        remarks="由旧版单条检测接口创建，请补充样品和附件后由 QC 复核",
    )
    test = ResidueTest(
        lot_id=lot.id,
        tested_at=payload.tested_at,
        item=payload.item,
        result=payload.result,
        limit_value=payload.limit_value,
        unit=payload.unit,
        passed=1 if calculated_passed else 0,
        source=payload.source,
        report_no=payload.report_no,
    )
    report.items.append(test)
    db.add(report)
    # 已放行和已出库完成的批次都要能被不合格结果冻结：
    # 货出完了才抽检出问题的场景现实中很常见（召回）
    if not calculated_passed and lot.status in {"released", "harvested"}:
        previous = lot.status
        lot.status = "suspended"
        db.add(
            LotStatusLog(
                lot_id=lot.id,
                from_status=previous,
                to_status="suspended",
                reason="新增不合格检测结果，自动暂停放行",
                operator=user.username,
            )
        )
    write_audit(
        db,
        user,
        action="add_test",
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail={"item": payload.item, "passed": calculated_passed, "report_no": payload.report_no},
    )
    db.commit()
    db.refresh(test)
    return ResidueTestOut.model_validate(test)


def list_residue_tests(db: Session, lot_id: int) -> list[ResidueTestOut]:
    rows = db.scalars(
        select(ResidueTest)
        .where(ResidueTest.lot_id == lot_id)
        .order_by(ResidueTest.tested_at.desc(), ResidueTest.id.desc())
    ).all()
    return [ResidueTestOut.model_validate(row) for row in rows]


DECLARATION = (
    "本合格证所载产品产自承诺主体自有基地，生产过程中使用的农业投入品符合国家规定，"
    "安全间隔期已满足要求，产品经检测符合农产品质量安全标准。本主体对上述承诺负责，"
    "愿承担相应法律责任。"
)


def _lot_origin(db: Session, lot: HarvestLot) -> tuple[CropCycle | None, Plot | None, Site | None]:
    cycle = db.get(CropCycle, lot.crop_cycle_id)
    plot = db.get(Plot, cycle.plot_id) if cycle else None
    site = db.get(Site, plot.base_id) if plot else None
    return cycle, plot, site


def build_certificate_snapshot(db: Session, lot: HarvestLot) -> dict:
    """生成证面要素快照。

    快照的意义是「开证时点不可变」：之后基地改名、批次数量调整，
    已签发的证面内容不能被追溯篡改。
    """
    cycle, plot, site = _lot_origin(db, lot)
    tests, _pending_reports, _rejected_reports = test_evidence(db, lot.id)
    tests = sorted(tests, key=lambda item: item.id)
    harvest_date = lot.actual_harvest_date or lot.planned_harvest_date
    return {
        "issuer_org": site.base_name if site else None,
        "issuer_code": site.credit_code if site else None,
        "origin_place": (site.address if site and site.address else None),
        "base_code": site.base_code if site else None,
        "contact_name": site.contact_name if site else None,
        "contact_phone": site.contact_phone if site else None,
        "product_name": cycle.crop_name if cycle else None,
        "variety": cycle.variety if cycle else None,
        "crop_category": cycle.crop_category if cycle else None,
        "plot_code": plot.plot_code if plot else None,
        "plot_name": plot.name if plot else None,
        "quantity": str(lot.quantity) if lot.quantity is not None else None,
        "quantity_unit": lot.quantity_unit,
        "harvest_date": harvest_date.isoformat() if harvest_date else None,
        "test_summary": {
            "count": len(tests),
            "passed": all(t.passed == 1 for t in tests) if tests else False,
            "items": sorted({t.item for t in tests}),
            "report_nos": [t.report_no for t in tests if t.report_no],
            "latest_tested_at": max(
                (t.tested_at for t in tests if t.tested_at), default=None
            ).isoformat()
            if any(t.tested_at for t in tests)
            else None,
        },
        "declaration": DECLARATION,
        "rule_version": "2026.1",
        "check_run_id": lot.latest_check_run_id,
        "released_at": lot.released_at.isoformat() if lot.released_at else None,
    }


def evaluate_certificate(db: Session, lot: HarvestLot) -> CertificateEvaluateResponse:
    reasons: list[str] = []
    if lot.status != "released":
        reasons.append("批次尚未完成人工放行")
    check = db.get(CheckRun, lot.latest_check_run_id) if lot.latest_check_run_id else None
    if check is None or check.gate_status != "allowed":
        reasons.append("最新核查结论不是允许放行")
    if lot.actual_harvest_date is None:
        reasons.append("批次未登记实际采收日")
    if lot.quantity is None:
        reasons.append("批次未登记采收数量，无法开证")
    _cycle, _plot, site = _lot_origin(db, lot)
    if site is None:
        reasons.append("批次未关联基地主体")
    elif not site.address:
        reasons.append("基地缺少产地地址，无法开证")
    elif not site.contact_name or not site.contact_phone:
        reasons.append("基地缺少生产者联系人与电话，无法开证")
    tests, pending_reports, _rejected_reports = test_evidence(db, lot.id)
    if pending_reports:
        reasons.append(f"有 {pending_reports} 份检测报告尚未完成 QC 复核")
    if not tests:
        reasons.append("缺少经 QC 复核的检测报告")
    if any(test.passed != 1 for test in tests):
        reasons.append("存在不合格或结果未确认的检测记录")
    existing = db.scalar(
        select(Certificate).where(
            Certificate.lot_id == lot.id,
            Certificate.status == "issued",
        )
    )
    if existing:
        reasons.append("该批次已签发合格证")
    return CertificateEvaluateResponse(eligible=not reasons, reasons=reasons)


def issue_certificate(
    db: Session,
    lot: HarvestLot,
    user: User,
) -> CertificateOut:
    evaluation = evaluate_certificate(db, lot)
    if not evaluation.eligible:
        raise AppError(
            "CERTIFICATE_NOT_ELIGIBLE",
            "当前不满足开证条件",
            409,
            {"reasons": evaluation.reasons},
        )
    snapshot = build_certificate_snapshot(db, lot)
    certificate = Certificate(
        cert_no=f"QC-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}",
        lot_id=lot.id,
        status="issued",
        check_result={
            "check_run_id": lot.latest_check_run_id,
            "release_by": lot.release_by,
            "released_at": lot.released_at.isoformat() if lot.released_at else None,
        },
        snapshot_json=snapshot,
        verify_code=uuid.uuid4().hex[:16],
        issuer=user.username,
        issued_at=utcnow(),
    )
    db.add(certificate)
    write_audit(
        db,
        user,
        action="issue_certificate",
        entity_type="certificate",
        entity_id=certificate.cert_no,
        detail={
            "lot_id": lot.id,
            "quantity": snapshot["quantity"],
            "verify_code": certificate.verify_code,
        },
    )
    db.commit()
    db.refresh(certificate)
    return CertificateOut.model_validate(certificate)


def create_corrective_task(
    db: Session,
    lot: HarvestLot,
    payload: CorrectiveTaskCreate,
    user: User,
) -> CorrectiveTaskOut:
    check = db.get(CheckRun, payload.check_run_id)
    if check is None or check.lot_id != lot.id:
        raise AppError("CHECK_RUN_NOT_FOUND", "核查记录不属于当前批次", 404)
    task = CorrectiveTask(
        lot_id=lot.id,
        check_run_id=check.id,
        issue_code=payload.issue_code,
        disposition_type=payload.disposition_type,
        description=payload.description,
        assignee_id=payload.assignee_id,
        due_date=payload.due_date,
        status="open",
    )
    db.add(task)
    write_audit(
        db,
        user,
        action="create_corrective_task",
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail={"issue_code": payload.issue_code, "disposition_type": payload.disposition_type},
    )
    db.commit()
    db.refresh(task)
    return CorrectiveTaskOut.model_validate(task)


def list_corrective_tasks(db: Session, lot_id: int) -> list[CorrectiveTaskOut]:
    rows = db.scalars(
        select(CorrectiveTask)
        .where(CorrectiveTask.lot_id == lot_id)
        .order_by(CorrectiveTask.id.desc())
    ).all()
    return [CorrectiveTaskOut.model_validate(row) for row in rows]


def start_corrective_task(
    db: Session,
    task: CorrectiveTask,
    payload: CorrectiveTaskStart,
    user: User,
) -> CorrectiveTaskOut:
    if user.role not in {"admin", "data_steward"}:
        raise AppError("TASK_START_FORBIDDEN", "仅数据与检测员可以开始并录入处置任务", 403)
    if task.status != "open":
        raise AppError("TASK_STATUS_CONFLICT", "只有待处理任务可以开始处理", 409)
    task.status = "in_progress"
    task.evidence_json = {
        **(task.evidence_json or {}),
        "started_by": user.username,
        "started_at": utcnow().isoformat(),
        "start_note": payload.note,
    }
    write_audit(
        db,
        user,
        action="start_corrective_task",
        entity_type="corrective_task",
        entity_id=task.id,
        detail={"note": payload.note},
    )
    db.commit()
    db.refresh(task)
    return CorrectiveTaskOut.model_validate(task)


def submit_corrective_task(
    db: Session,
    task: CorrectiveTask,
    payload: CorrectiveTaskSubmit,
    user: User,
) -> CorrectiveTaskOut:
    if user.role not in {"admin", "data_steward"}:
        raise AppError("TASK_SUBMIT_FORBIDDEN", "仅数据与检测员可以代录并提交现场结果", 403)
    if task.status not in {"open", "in_progress"}:
        raise AppError("TASK_STATUS_CONFLICT", "当前任务不能提交复核", 409)
    task.status = "submitted"
    task.handling_result = payload.result.strip()
    task.submitted_by = user.username
    task.submitted_at = utcnow()
    task.evidence_json = {
        **(task.evidence_json or {}),
        **payload.evidence,
        "entry_note": payload.note,
    }
    write_audit(
        db,
        user,
        action="submit_corrective_task",
        entity_type="corrective_task",
        entity_id=task.id,
        detail={
            "result": task.handling_result,
            "assignee_name": task.assignee_name,
            "note": payload.note,
        },
    )
    db.commit()
    db.refresh(task)
    return CorrectiveTaskOut.model_validate(task)


def review_corrective_task(
    db: Session,
    task: CorrectiveTask,
    payload: CorrectiveTaskReview,
    user: User,
) -> CorrectiveTaskOut:
    if user.role != "qc":
        raise AppError("TASK_REVIEW_FORBIDDEN", "仅质量放行员可以复核处置结果", 403)
    if task.status != "submitted":
        raise AppError("TASK_STATUS_CONFLICT", "只有待复核任务可以复核", 409)
    task.reviewed_by = user.username
    task.reviewed_at = utcnow()
    task.review_note = payload.note
    if payload.decision == "approve":
        task.status = "closed"
        task.closed_by = user.username
        task.closed_at = task.reviewed_at
    else:
        task.status = "in_progress"
        task.closed_by = None
        task.closed_at = None
    write_audit(
        db,
        user,
        action="review_corrective_task",
        entity_type="corrective_task",
        entity_id=task.id,
        detail={
            "decision": payload.decision,
            "note": payload.note,
            "handling_result": task.handling_result,
        },
    )
    db.commit()
    db.refresh(task)
    return CorrectiveTaskOut.model_validate(task)


def close_corrective_task(
    db: Session,
    task: CorrectiveTask,
    payload: CorrectiveTaskClose,
    user: User,
) -> CorrectiveTaskOut:
    """兼容旧入口：关闭必须经过 QC 复核，不再允许直接改状态。"""
    return review_corrective_task(
        db,
        task,
        CorrectiveTaskReview(decision="approve", note=payload.note),
        user,
    )
