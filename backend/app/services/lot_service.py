import hashlib
import json
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppError
from app.engine.phi import dose_exceeds, earliest_allowed_date
from app.models.business import (
    Alert,
    Certificate,
    CheckRun,
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    LotStatusLog,
    PesticideRegistration,
    Plot,
    ResidueTest,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.models.mixins import utcnow
from app.schemas.business import (
    CheckIssue,
    CheckRunOut,
    HarvestLotCreate,
    HarvestLotOut,
    HarvestLotUpdate,
    LotDecisionRequest,
)
from app.services.audit_service import write_audit
from app.services.residue_test_service import test_evidence


ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "planned": {"pending_release", "cancelled"},
    "pending_release": {"released", "cancelled"},
    "released": {"harvested", "suspended"},
    "suspended": {"pending_release"},
    # 货已出完（harvested）之后仍可能被抽检判不合格，必须允许转为暂停
    "harvested": {"closed", "suspended"},
}


def _lot_scope_statement():
    return (
        select(HarvestLot)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .join(Site, Site.id == Plot.base_id)
    )


def get_lot_or_404(db: Session, lot_id: int, user: User) -> HarvestLot:
    stmt = _lot_scope_statement().where(HarvestLot.id == lot_id)
    lot = db.scalar(stmt)
    if lot is None:
        raise AppError("LOT_NOT_FOUND", "采收批次不存在", 404)
    base_id = db.scalar(select(Plot.base_id).where(Plot.id == lot.cycle.plot_id))
    if user.role != "admin" and base_id != user.base_id:
        raise AppError("LOT_NOT_FOUND", "采收批次不存在", 404)
    return lot


def lot_to_out(db: Session, lot: HarvestLot) -> HarvestLotOut:
    cycle = lot.cycle
    plot = db.get(Plot, cycle.plot_id) if cycle else None
    site = db.get(Site, plot.base_id) if plot else None
    latest = db.get(CheckRun, lot.latest_check_run_id) if lot.latest_check_run_id else None
    return HarvestLotOut(
        id=lot.id,
        lot_no=lot.lot_no,
        crop_cycle_id=lot.crop_cycle_id,
        planned_harvest_date=lot.planned_harvest_date,
        actual_harvest_date=lot.actual_harvest_date,
        quantity=lot.quantity,
        quantity_unit=lot.quantity_unit,
        status=lot.status,
        latest_check_run_id=lot.latest_check_run_id,
        release_by=lot.release_by,
        released_at=lot.released_at,
        created_by=lot.created_by,
        created_at=lot.created_at,
        updated_at=lot.updated_at,
        crop_name=cycle.crop_name if cycle else None,
        plot_code=plot.plot_code if plot else None,
        plot_name=plot.name if plot else None,
        base_name=site.base_name if site else None,
        latest_check=CheckRunOut.model_validate(latest) if latest else None,
    )


def create_lot(db: Session, payload: HarvestLotCreate, user: User) -> HarvestLotOut:
    cycle = db.scalar(
        select(CropCycle)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(CropCycle.id == payload.crop_cycle_id)
    )
    if cycle is None:
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    plot = db.get(Plot, cycle.plot_id)
    if user.role != "admin" and (plot is None or plot.base_id != user.base_id):
        raise AppError("CROP_CYCLE_NOT_FOUND", "种植茬口不存在", 404)
    exists = db.scalar(select(HarvestLot.id).where(HarvestLot.lot_no == payload.lot_no))
    if exists:
        raise AppError("LOT_NO_EXISTS", "批次号已存在", 409)
    active_same_day = db.scalar(
        select(HarvestLot.id).where(
            HarvestLot.crop_cycle_id == payload.crop_cycle_id,
            HarvestLot.planned_harvest_date == payload.planned_harvest_date,
            HarvestLot.status.notin_(["cancelled", "closed"]),
        )
    )
    if active_same_day:
        raise AppError("LOT_PLAN_CONFLICT", "同一茬口同一计划采收日只允许一个活跃批次", 409)
    lot = HarvestLot(
        lot_no=payload.lot_no,
        crop_cycle_id=payload.crop_cycle_id,
        planned_harvest_date=payload.planned_harvest_date,
        quantity=payload.quantity,
        quantity_unit=payload.quantity_unit,
        status="planned",
        created_by=user.username,
    )
    db.add(lot)
    db.flush()
    db.add(
        LotStatusLog(
            lot_id=lot.id,
            from_status=None,
            to_status="planned",
            reason="创建批次",
            operator=user.username,
        )
    )
    write_audit(
        db,
        user,
        action="create",
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail={"lot_no": lot.lot_no},
    )
    db.commit()
    db.refresh(lot)
    return lot_to_out(db, lot)


def list_lots(
    db: Session,
    user: User,
    *,
    page: int,
    page_size: int,
    status: str | None,
    base_id: int | None,
    start_date: date | None,
    end_date: date | None,
) -> tuple[list[HarvestLotOut], int]:
    stmt = _lot_scope_statement()
    count_stmt = (
        select(func.count(HarvestLot.id))
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    filters = []
    if status:
        filters.append(HarvestLot.status == status)
    if base_id:
        filters.append(Plot.base_id == base_id)
    if user.role != "admin":
        if user.base_id is None:
            return [], 0
        filters.append(Plot.base_id == user.base_id)
    if start_date:
        filters.append(HarvestLot.planned_harvest_date >= start_date)
    if end_date:
        filters.append(HarvestLot.planned_harvest_date <= end_date)
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    total = int(db.scalar(count_stmt) or 0)
    rows = db.scalars(
        stmt.order_by(
            HarvestLot.planned_harvest_date.desc(),
            HarvestLot.id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return [lot_to_out(db, lot) for lot in rows], total


def update_lot(
    db: Session,
    lot: HarvestLot,
    payload: HarvestLotUpdate,
    user: User,
) -> HarvestLotOut:
    if lot.status not in {"planned", "pending_release"}:
        raise AppError("LOT_STATUS_CONFLICT", "当前状态不允许修改计划信息", 409)
    changed = payload.model_dump(exclude_unset=True)
    if not changed:
        return lot_to_out(db, lot)
    for key, value in changed.items():
        setattr(lot, key, value)
    lot.updated_at = utcnow()
    write_audit(
        db,
        user,
        action="update",
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail=changed,
    )
    db.commit()
    db.refresh(lot)
    return lot_to_out(db, lot)


def delete_lot(db: Session, lot: HarvestLot, user: User) -> None:
    if lot.status != "planned":
        raise AppError("LOT_STATUS_CONFLICT", "仅草稿批次可以删除", 409)
    downstream = [
        db.scalar(select(func.count()).select_from(CheckRun).where(CheckRun.lot_id == lot.id)),
        db.scalar(select(func.count()).select_from(ResidueTest).where(ResidueTest.lot_id == lot.id)),
        db.scalar(select(func.count()).select_from(Certificate).where(Certificate.lot_id == lot.id)),
    ]
    if any(int(item or 0) > 0 for item in downstream):
        raise AppError("LOT_HAS_DOWNSTREAM", "批次已有核查、检测或证书记录，不能删除", 409)
    write_audit(
        db,
        user,
        action="delete",
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail={"lot_no": lot.lot_no},
    )
    db.delete(lot)
    db.commit()


def _registration_effective(
    registration: PesticideRegistration,
    business_date: date,
) -> bool:
    if business_date < registration.effective_from:
        return False
    if registration.effective_to and business_date > registration.effective_to:
        return False
    if registration.revoked_at and business_date >= registration.revoked_at:
        return False
    return True


def evaluate_lot(db: Session, lot: HarvestLot) -> tuple[str, list[dict[str, Any]], dict[str, Any], str]:
    cycle = lot.cycle
    events = db.scalars(
        select(SprayEvent)
        .where(SprayEvent.crop_cycle_id == lot.crop_cycle_id)
        .options(
            selectinload(SprayEvent.items).selectinload(SprayItem.registration),
        )
    ).all()
    issues: list[CheckIssue] = []
    phi_values: list[tuple[date, int]] = []
    reg_counts: dict[str, int] = {}
    evidence_items: list[dict[str, Any]] = []
    for event in events:
        if event.spray_date is None:
            issues.append(
                CheckIssue(
                    code="SPRAY_DATE_MISSING",
                    severity="undecidable",
                    message="施药记录缺少施药日期",
                    evidence={"spray_event_id": event.id},
                )
            )
        for item in event.items:
            registration = item.registration
            if not item.reg_no_confirmed or registration is None:
                issues.append(
                    CheckIssue(
                        code="REGISTRATION_UNCONFIRMED",
                        severity="undecidable",
                        message="施药明细尚未确认登记证版本",
                        evidence={"spray_item_id": item.id},
                    )
                )
                continue
            reg_counts[registration.registration_no] = (
                reg_counts.get(registration.registration_no, 0) + 1
            )
            evidence_item = {
                "spray_item_id": item.id,
                "spray_event_id": event.id,
                "spray_date": event.spray_date.isoformat() if event.spray_date else None,
                "registration_no": registration.registration_no,
                "reg_version": registration.label_version,
                "dose": str(item.dose) if item.dose is not None else None,
                "dose_unit": item.dose_unit,
            }
            evidence_items.append(evidence_item)
            if event.spray_date is None:
                continue
            if not _registration_effective(registration, event.spray_date):
                issues.append(
                    CheckIssue(
                        code="REGISTRATION_NOT_EFFECTIVE",
                        severity="blocked",
                        message="施药日对应的登记证版本无效或已撤销",
                        evidence=evidence_item,
                    )
                )
            if cycle.crop_code not in registration.approved_crops:
                issues.append(
                    CheckIssue(
                        code="CROP_NOT_APPROVED",
                        severity="blocked",
                        message="登记证未核准该作物",
                        evidence={**evidence_item, "crop_code": cycle.crop_code},
                    )
                )
            phi_days = registration.phi_days_by_crop.get(cycle.crop_code)
            if phi_days is None:
                issues.append(
                    CheckIssue(
                        code="PHI_MISSING",
                        severity="undecidable",
                        message="登记证缺少本作物的安全间隔期",
                        evidence=evidence_item,
                    )
                )
            else:
                phi_values.append((event.spray_date, int(phi_days)))
            if item.dose is None:
                issues.append(
                    CheckIssue(
                        code="DOSE_MISSING",
                        severity="undecidable",
                        message="施药明细缺少剂量，无法完成合规判定",
                        evidence=evidence_item,
                    )
                )
            if dose_exceeds(item.dose, registration.max_dose_per_mu):
                issues.append(
                    CheckIssue(
                        code="DOSE_EXCEEDED",
                        severity="blocked",
                        message="施药剂量超过登记证上限",
                        evidence={
                            **evidence_item,
                            "max_dose": str(registration.max_dose_per_mu),
                        },
                    )
                )
    for registration_no, count in reg_counts.items():
        registration = db.scalar(
            select(PesticideRegistration)
            .where(PesticideRegistration.registration_no == registration_no)
            .order_by(PesticideRegistration.effective_from.desc())
            .limit(1)
        )
        if (
            registration
            and registration.max_times_per_season is not None
            and count > registration.max_times_per_season
        ):
            issues.append(
                CheckIssue(
                    code="TIMES_EXCEEDED",
                    severity="blocked",
                    message="本茬施药次数超过登记证规定",
                    evidence={
                        "registration_no": registration_no,
                        "actual_times": count,
                        "max_times": registration.max_times_per_season,
                    },
                )
            )
    earliest = earliest_allowed_date(phi_values)
    # 判定基准日：已填实际采收日就用实际日，否则用计划日（采收前预检）
    # 只认计划日会放过「计划明天采、今天提前采」这类最高频的真实违规
    judge_date = lot.actual_harvest_date or lot.planned_harvest_date
    judge_basis = "actual" if lot.actual_harvest_date else "planned"
    if earliest and judge_date < earliest:
        issues.append(
            CheckIssue(
                code="PHI_NOT_SATISFIED",
                severity="blocked",
                message=(
                    "实际采收日早于安全间隔期结束日"
                    if judge_basis == "actual"
                    else "计划采收日早于安全间隔期结束日"
                ),
                evidence={
                    "judge_date": judge_date.isoformat(),
                    "judge_basis": judge_basis,
                    "planned_harvest_date": lot.planned_harvest_date.isoformat(),
                    "actual_harvest_date": (
                        lot.actual_harvest_date.isoformat() if lot.actual_harvest_date else None
                    ),
                    "earliest_allowed_date": earliest.isoformat(),
                    "days_short": (earliest - judge_date).days,
                },
            )
        )
    tests, pending_reports, rejected_reports = test_evidence(db, lot.id)
    if pending_reports:
        issues.append(
            CheckIssue(
                code="RESIDUE_REPORT_PENDING_REVIEW",
                severity="undecidable",
                message=f"有 {pending_reports} 份检测报告尚待 QC 复核",
                evidence={"pending_reports": pending_reports},
            )
        )
    if not tests:
        issues.append(
            CheckIssue(
                code="RESIDUE_TEST_MISSING",
                severity="needs_review",
                message="批次尚无经 QC 复核的检测报告",
                evidence={"rejected_reports": rejected_reports},
            )
        )
    elif any(test.passed != 1 for test in tests):
        issues.append(
            CheckIssue(
                code="RESIDUE_TEST_FAILED",
                severity="blocked",
                message="存在不合格或结果未确认的检测记录",
                evidence={"failed_test_ids": [test.id for test in tests if test.passed != 1]},
            )
        )
    severities = {issue.severity for issue in issues}
    if "blocked" in severities:
        gate_status = "blocked"
    elif "undecidable" in severities:
        gate_status = "undecidable"
    elif "needs_review" in severities:
        gate_status = "needs_review"
    else:
        gate_status = "allowed"
    evidence = {
        "sprays": evidence_items,
        "earliest_allowed_date": earliest.isoformat() if earliest else None,
        "residue_test_count": len(tests),
        "pending_residue_reports": pending_reports,
        "rejected_residue_reports": rejected_reports,
        "crop_code": cycle.crop_code,
        "judge_date": judge_date.isoformat(),
        "judge_basis": judge_basis,
    }
    hash_payload = {
        "lot_id": lot.id,
        "planned_harvest_date": lot.planned_harvest_date.isoformat(),
        # 实际采收日参与哈希：日期一变，旧核查结论就不能复用
        "actual_harvest_date": (
            lot.actual_harvest_date.isoformat() if lot.actual_harvest_date else None
        ),
        "evidence": evidence,
        "issues": [issue.model_dump() for issue in issues],
        "rule_version": "2026.1",
    }
    input_hash = hashlib.sha256(
        json.dumps(hash_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return gate_status, [issue.model_dump() for issue in issues], evidence, input_hash


def run_check(db: Session, lot: HarvestLot, user: User) -> CheckRunOut:
    return run_check_with_meta(db, lot, user)[0]


TASK_ROLE_BY_DISPOSITION = {
    "delay": "operator",
    "add_test": "data_steward",
    "retest": "data_steward",
    "retest_or_dispose": "qc",
    "hold": "qc",
    "supplement_evidence": "operator",
    "supplement_certificate": "data_steward",
    "stop_or_recheck_label": "operator",
    "hard_block_review": "qc",
    "manual_review": "qc",
}


def _task_assignee(db: Session, lot: HarvestLot, disposition: str) -> int | None:
    role = TASK_ROLE_BY_DISPOSITION.get(disposition, "operator")
    base_id = db.scalar(
        select(Plot.base_id)
        .join(CropCycle, CropCycle.plot_id == Plot.id)
        .where(CropCycle.id == lot.crop_cycle_id)
    )
    stmt = select(User.id).where(User.role == role, User.status == 1)
    if role != "admin" and base_id is not None:
        stmt = stmt.where(User.base_id == base_id)
    assignee_id = db.scalar(stmt.order_by(User.id).limit(1))
    if assignee_id is None:
        assignee_id = db.scalar(
            select(User.id)
            .where(User.role == role, User.status == 1)
            .order_by(User.id)
        )
    return int(assignee_id) if assignee_id is not None else None


def run_check_with_meta(db: Session, lot: HarvestLot, user: User) -> tuple[CheckRunOut, bool]:
    """执行核查，并返回「本次是否真正新建了核查记录」。

    核查记录是不可变审计凭证：相同 input_hash 会复用既有记录，不会重复落库。
    撤销时必须以这个标记为准，只有本次新建的记录才能删，
    否则会把之前某次核查（连同它的处置任务与预警）误删。
    """
    gate_status, issues, evidence, input_hash = evaluate_lot(db, lot)
    existing = db.scalar(
        select(CheckRun).where(
            CheckRun.lot_id == lot.id,
            CheckRun.input_hash == input_hash,
        )
    )
    created = False
    if existing is None:
        created = True
        existing = CheckRun(
            lot_id=lot.id,
            input_hash=input_hash,
            gate_status=gate_status,
            issues_json=issues,
            evidence_json=evidence,
            trace_id=f"chk_{uuid.uuid4().hex[:16]}",
        )
        db.add(existing)
        db.flush()
        disposition_map = {
            "PHI_NOT_SATISFIED": "delay",
            "REGISTRATION_UNCONFIRMED": "supplement_evidence",
            "REGISTRATION_NOT_EFFECTIVE": "supplement_certificate",
            "CROP_NOT_APPROVED": "stop_or_recheck_label",
            "PHI_MISSING": "supplement_certificate",
            "DOSE_MISSING": "supplement_evidence",
            "DOSE_EXCEEDED": "hard_block_review",
            "TIMES_EXCEEDED": "hard_block_review",
            "RESIDUE_TEST_MISSING": "add_test",
            "RESIDUE_TEST_FAILED": "retest_or_dispose",
            "SPRAY_DATE_MISSING": "supplement_evidence",
        }
        active_tasks = db.scalars(
            select(CorrectiveTask)
            .where(
                CorrectiveTask.lot_id == lot.id,
                CorrectiveTask.status.in_(["open", "in_progress", "submitted"]),
            )
            .order_by(CorrectiveTask.id.desc())
        ).all()
        active_by_issue: dict[str, CorrectiveTask] = {}
        for task in active_tasks:
            active_by_issue.setdefault(task.issue_code, task)

        for issue in issues:
            if issue["severity"] not in {"blocked", "undecidable", "needs_review"}:
                continue
            disposition = disposition_map.get(issue["code"], "manual_review")
            task = active_by_issue.get(issue["code"])
            if task is not None:
                if task.status in {"open", "in_progress"}:
                    task.check_run_id = existing.id
                    task.description = issue["message"]
                    task.disposition_type = disposition
                    if task.assignee_id is None:
                        task.assignee_id = _task_assignee(db, lot, disposition)
                    if task.due_date is None:
                        task.due_date = date.today() + timedelta(
                            days=1 if issue["severity"] == "blocked" else 2
                        )
                continue
            db.add(
                CorrectiveTask(
                    lot_id=lot.id,
                    check_run_id=existing.id,
                    issue_code=issue["code"],
                    disposition_type=disposition,
                    description=issue["message"],
                    assignee_id=_task_assignee(db, lot, disposition),
                    due_date=date.today()
                    + timedelta(days=1 if issue["severity"] == "blocked" else 2),
                    status="open",
                )
            )
        if gate_status in {"blocked", "undecidable"}:
            dedupe_key = f"check:{existing.id}:{gate_status}"
            db.add(
                Alert(
                    base_id=db.scalar(
                        select(Plot.base_id)
                        .join(CropCycle, CropCycle.plot_id == Plot.id)
                        .where(CropCycle.id == lot.crop_cycle_id)
                    ),
                    alert_type="check_blocked",
                    severity="critical" if gate_status == "blocked" else "warning",
                    title=f"批次 {lot.lot_no} 核查{gap_label(gate_status)}",
                    message="；".join(issue["message"] for issue in issues),
                    entity_type="harvest_lot",
                    entity_id=str(lot.id),
                    dedupe_key=dedupe_key,
                )
            )
    lot.latest_check_run_id = existing.id
    if lot.status in {"planned", "suspended"}:
        previous = lot.status
        lot.status = "pending_release"
        db.add(
            LotStatusLog(
                lot_id=lot.id,
                from_status=previous,
                to_status=lot.status,
                reason="生成核查运行",
                operator=user.username,
            )
        )
    write_audit(
        db,
        user,
        action="check",
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail={"check_run_id": existing.id, "gate_status": gate_status},
    )
    db.commit()
    db.refresh(existing)
    return CheckRunOut.model_validate(existing), created


def gap_label(gate_status: str) -> str:
    return "已阻断" if gate_status == "blocked" else "证据不足"


def decision_lot(
    db: Session,
    lot: HarvestLot,
    payload: LotDecisionRequest,
    user: User,
) -> HarvestLotOut:
    if user.role not in {"qc", "admin"}:
        raise AppError("PERMISSION_DENIED", "仅质量放行人员可以执行该决定", 403)
    if user.role == "admin" and payload.action == "release":
        raise AppError("PERMISSION_DENIED", "管理员不能替代 QC 执行人工放行", 403)
    if payload.action == "release":
        if lot.status != "pending_release":
            raise AppError("LOT_STATUS_CONFLICT", "只有待放行批次可以执行放行", 409)
        # 放行必须落定实际采收日，安全间隔期不能拿计划日糊弄过去
        effective_actual = payload.actual_harvest_date or lot.actual_harvest_date
        if effective_actual is None:
            raise AppError(
                "ACTUAL_HARVEST_DATE_REQUIRED",
                "放行前必须填写实际采收日",
                409,
            )
        # 货还没采就放行，等于用计划日冒充实际日，安全间隔期也就无从谈起
        if effective_actual > date.today():
            raise AppError(
                "ACTUAL_HARVEST_DATE_INVALID",
                f"实际采收日 {effective_actual} 晚于今天，不能提前放行",
                409,
            )
        check = db.get(CheckRun, lot.latest_check_run_id) if lot.latest_check_run_id else None
        if check is None or check.gate_status != "allowed":
            raise AppError("RELEASE_NOT_ALLOWED", "最新核查结论不是 allowed，不能放行", 409)
        judge_date = (check.evidence_json or {}).get("judge_date")
        if judge_date != effective_actual.isoformat():
            raise AppError(
                "CHECK_STALE",
                "最新核查未基于该实际采收日，请按实际采收日重新核查后再放行",
                409,
                {"check_judge_date": judge_date, "actual_harvest_date": effective_actual.isoformat()},
            )
        open_blockers = db.scalar(
            select(func.count())
            .select_from(CorrectiveTask)
            .where(
                CorrectiveTask.lot_id == lot.id,
                CorrectiveTask.status.in_(["open", "in_progress", "submitted"]),
            )
        )
        if int(open_blockers or 0) > 0:
            raise AppError("OPEN_CORRECTIVE_TASKS", "仍有未关闭的处置任务，不能放行", 409)
        target = "released"
        lot.actual_harvest_date = effective_actual
        lot.release_by = user.username
        lot.released_at = utcnow()
    elif payload.action == "suspend":
        # 已出库完成的批次同样要能暂停：抽检不合格时需要冻结追溯
        if lot.status not in {"released", "harvested"}:
            raise AppError("LOT_STATUS_CONFLICT", "只有已放行批次可以暂停", 409)
        target = "suspended"
    else:
        if lot.status not in {"planned", "pending_release"}:
            raise AppError("LOT_STATUS_CONFLICT", "当前状态不允许取消", 409)
        target = "cancelled"
    if target not in ALLOWED_TRANSITIONS.get(lot.status, set()):
        raise AppError("LOT_STATUS_CONFLICT", "非法批次状态转移", 409)
    previous = lot.status
    lot.status = target
    db.add(
        LotStatusLog(
            lot_id=lot.id,
            from_status=previous,
            to_status=target,
            reason=payload.reason or payload.action,
            operator=user.username,
        )
    )
    write_audit(
        db,
        user,
        action=payload.action,
        entity_type="harvest_lot",
        entity_id=lot.id,
        detail={"reason": payload.reason, "signature": payload.signature},
    )
    db.commit()
    db.refresh(lot)
    return lot_to_out(db, lot)
