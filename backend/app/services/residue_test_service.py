"""农药残留检测报告、项目明细和 QC 复核。"""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.business import (
    HarvestLot,
    LotStatusLog,
    ResidueTest,
    ResidueTestReport,
)
from app.models.mixins import utcnow
from app.models.system import User
from app.schemas.business import (
    ResidueTestItemCreate,
    ResidueTestOut,
    ResidueTestReportCreate,
    ResidueTestReportOut,
    ResidueTestReportReview,
)
from app.services.audit_service import write_audit


ALLOWED_ATTACHMENT_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".docx"}


def _attachment_dir() -> Path:
    path = settings.resolve_path(settings.upload_dir) / "test-reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save_attachment(filename: str, content: bytes) -> tuple[str, str, int]:
    original = Path(filename or "").name
    suffix = Path(original).suffix.lower()
    if suffix not in ALLOWED_ATTACHMENT_SUFFIXES:
        raise AppError(
            "TEST_ATTACHMENT_TYPE_INVALID",
            "检测报告附件仅支持 PDF、图片或 DOCX",
            422,
        )
    if not content:
        raise AppError("TEST_ATTACHMENT_EMPTY", "检测报告附件不能为空", 422)
    max_bytes = settings.upload_max_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise AppError(
            "TEST_ATTACHMENT_TOO_LARGE",
            f"检测报告附件不能超过 {settings.upload_max_mb} MB",
            422,
        )
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    path = _attachment_dir() / stored_name
    path.write_bytes(content)
    return original[:255], stored_name, len(content)


def attachment_path(stored_name: str) -> Path:
    safe = Path(stored_name).name
    return _attachment_dir() / safe


def _item_passed(item: ResidueTestItemCreate) -> bool:
    if item.below_detection:
        if item.detection_limit is None:
            raise AppError(
                "TEST_DETECTION_LIMIT_REQUIRED",
                f"{item.item} 未检出时必须填写检出限",
                422,
            )
        if item.detection_limit > item.limit_value:
            raise AppError(
                "TEST_DETECTION_LIMIT_INVALID",
                f"{item.item} 的检出限高于限量值，无法证明未超标",
                422,
            )
        return True
    if item.result is None:
        raise AppError(
            "TEST_RESULT_REQUIRED",
            f"{item.item} 缺少检测结果",
            422,
        )
    return item.result <= item.limit_value


def report_out(report: ResidueTestReport) -> ResidueTestReportOut:
    items = sorted(report.items, key=lambda item: item.id)
    return ResidueTestReportOut(
        id=report.id,
        lot_id=report.lot_id,
        report_no=report.report_no,
        lab_name=report.lab_name,
        sample_no=report.sample_no,
        sampled_at=report.sampled_at,
        sampled_by=report.sampled_by,
        sample_location=report.sample_location,
        sampling_method=report.sampling_method,
        received_at=report.received_at,
        reported_at=report.reported_at,
        source_type=report.source_type,
        attachment_name=report.attachment_name,
        attachment_download_path=(
            f"/api/v1/lots/{report.lot_id}/test-reports/{report.id}/attachment"
            if report.attachment_path
            else None
        ),
        remarks=report.remarks,
        status=report.status,
        submitted_by=report.submitted_by,
        submitted_at=report.submitted_at,
        reviewed_by=report.reviewed_by,
        reviewed_at=report.reviewed_at,
        review_note=report.review_note,
        created_at=report.created_at,
        items=[ResidueTestOut.model_validate(item) for item in items],
    )


def create_report(
    db: Session,
    lot: HarvestLot,
    payload: ResidueTestReportCreate,
    user: User,
    *,
    attachment_filename: str,
    attachment_content: bytes,
) -> ResidueTestReportOut:
    lab_name = (payload.lab_name or "").strip() or None
    duplicate = db.scalar(
        select(ResidueTestReport.id).where(
            ResidueTestReport.report_no == payload.report_no,
            ResidueTestReport.lab_name.is_(None)
            if lab_name is None
            else ResidueTestReport.lab_name == lab_name,
        )
    )
    if duplicate:
        raise AppError("TEST_REPORT_EXISTS", "同一实验室的报告编号已存在", 409)

    passed_flags = [_item_passed(item) for item in payload.items]
    original_name, stored_name, size = _save_attachment(
        attachment_filename,
        attachment_content,
    )
    report = ResidueTestReport(
        lot_id=lot.id,
        report_no=payload.report_no,
        lab_name=lab_name,
        sample_no=payload.sample_no,
        sampled_at=payload.sampled_at,
        sampled_by=payload.sampled_by,
        sample_location=payload.sample_location,
        sampling_method=payload.sampling_method,
        received_at=payload.received_at,
        reported_at=payload.reported_at,
        source_type=payload.source_type,
        attachment_name=original_name,
        attachment_path=stored_name,
        attachment_size=size,
        remarks=payload.remarks,
        status="pending_review",
        submitted_by=user.username,
        submitted_at=utcnow(),
    )
    for item_payload, passed in zip(payload.items, passed_flags, strict=True):
        report.items.append(
            ResidueTest(
                lot_id=lot.id,
                tested_at=(
                    payload.reported_at.date()
                    if payload.reported_at
                    else payload.sampled_at.date()
                    if payload.sampled_at
                    else None
                ),
                item=item_payload.item,
                result=item_payload.result,
                limit_value=item_payload.limit_value,
                detection_limit=item_payload.detection_limit,
                unit=item_payload.unit,
                passed=1 if passed else 0,
                below_detection=1 if item_payload.below_detection else 0,
                method=item_payload.method,
                source=payload.source_type,
                report_no=payload.report_no,
            )
        )
    db.add(report)
    write_audit(
        db,
        user,
        action="create_test_report",
        entity_type="residue_test_report",
        entity_id=report.report_no,
        detail={
            "lot_id": lot.id,
            "sample_no": report.sample_no,
            "items": len(report.items),
            "attachment": original_name,
        },
    )
    try:
        db.commit()
    except Exception:
        attachment_path(stored_name).unlink(missing_ok=True)
        raise
    db.refresh(report)
    loaded = db.scalar(
        select(ResidueTestReport)
        .where(ResidueTestReport.id == report.id)
        .options(selectinload(ResidueTestReport.items))
    )
    return report_out(loaded)


def list_reports(db: Session, lot_id: int) -> list[ResidueTestReportOut]:
    rows = db.scalars(
        select(ResidueTestReport)
        .where(ResidueTestReport.lot_id == lot_id)
        .options(selectinload(ResidueTestReport.items))
        .order_by(ResidueTestReport.reported_at.desc(), ResidueTestReport.id.desc())
    ).all()
    return [report_out(report) for report in rows]


def get_report(
    db: Session,
    lot_id: int,
    report_id: int,
    *,
    for_update: bool = False,
) -> ResidueTestReport:
    stmt = (
        select(ResidueTestReport)
        .where(
            ResidueTestReport.id == report_id,
            ResidueTestReport.lot_id == lot_id,
        )
        .options(selectinload(ResidueTestReport.items))
    )
    if for_update:
        stmt = stmt.with_for_update()
    report = db.scalar(stmt)
    if report is None:
        raise AppError("TEST_REPORT_NOT_FOUND", "检测报告不存在", 404)
    return report


def review_report(
    db: Session,
    lot: HarvestLot,
    report: ResidueTestReport,
    payload: ResidueTestReportReview,
    user: User,
) -> ResidueTestReportOut:
    if report.status != "pending_review":
        raise AppError("TEST_REPORT_REVIEW_CONFLICT", "该报告已经复核", 409)
    if payload.decision == "reject" and not (payload.note or "").strip():
        raise AppError("TEST_REPORT_REJECT_NOTE_REQUIRED", "退回报告必须填写原因", 422)
    if payload.decision == "approve" and any(item.passed is None for item in report.items):
        raise AppError("TEST_REPORT_UNRESOLVED", "报告仍有未判定项目，不能通过复核", 422)

    report.status = "approved" if payload.decision == "approve" else "rejected"
    report.reviewed_by = user.username
    report.reviewed_at = utcnow()
    report.review_note = payload.note
    lot.latest_check_run_id = None

    if (
        report.status == "approved"
        and any(item.passed != 1 for item in report.items)
        and lot.status in {"released", "harvested"}
    ):
        previous = lot.status
        lot.status = "suspended"
        db.add(
            LotStatusLog(
                lot_id=lot.id,
                from_status=previous,
                to_status="suspended",
                reason="QC 复核检测报告发现不合格项目，自动暂停批次",
                operator=user.username,
            )
        )
    write_audit(
        db,
        user,
        action="review_test_report",
        entity_type="residue_test_report",
        entity_id=report.report_no,
        detail={
            "lot_id": lot.id,
            "decision": payload.decision,
            "note": payload.note,
        },
    )
    db.commit()
    db.refresh(report)
    return report_out(report)


def test_evidence(
    db: Session,
    lot_id: int,
) -> tuple[list[ResidueTest], int, int]:
    """返回已复核项目、待复核报告数、被退回报告数。"""
    reports = db.scalars(
        select(ResidueTestReport).where(ResidueTestReport.lot_id == lot_id)
    ).all()
    approved_ids = {report.id for report in reports if report.status == "approved"}
    items = (
        db.scalars(
            select(ResidueTest).where(
                ResidueTest.lot_id == lot_id,
                or_(
                    ResidueTest.report_id.in_(approved_ids),
                    # 仅兼容迁移前历史数据和旧测试夹具；所有新接口都会写 report_id。
                    ResidueTest.report_id.is_(None),
                ),
            )
        ).all()
        if approved_ids
        else db.scalars(
            select(ResidueTest).where(
                ResidueTest.lot_id == lot_id,
                ResidueTest.report_id.is_(None),
            )
        ).all()
    )
    pending = sum(report.status == "pending_review" for report in reports)
    rejected = sum(report.status == "rejected" for report in reports)
    return list(items), pending, rejected


__all__ = [
    "attachment_path",
    "create_report",
    "get_report",
    "list_reports",
    "report_out",
    "review_report",
    "test_evidence",
]
