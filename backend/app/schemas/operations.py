from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.schemas.business import ResidueTestReportOut
from app.schemas.common import APIModel


class CorrectiveTaskRecord(APIModel):
    id: int
    lot_id: int
    lot_no: str
    crop_name: str | None
    check_run_id: int
    issue_code: str
    disposition_type: str
    description: str
    assignee_id: int | None
    assignee_name: str | None
    assignee_role: str | None
    due_date: date | None
    status: str
    handling_result: str | None
    submitted_by: str | None
    submitted_at: datetime | None
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None
    overdue: bool
    closed_by: str | None
    closed_at: datetime | None
    created_at: datetime


class ResidueTestRecord(APIModel):
    id: int
    lot_id: int
    lot_no: str
    crop_name: str | None
    tested_at: date | None
    item: str
    result: Decimal | None
    limit_value: Decimal | None
    unit: str | None
    passed: bool
    source: str | None
    report_no: str | None
    created_at: datetime


class ResidueTestReportRecord(ResidueTestReportOut):
    lot_no: str
    crop_name: str | None
    plot_code: str | None
    base_name: str | None


class CertificateRecord(APIModel):
    id: int
    cert_no: str
    lot_id: int
    lot_no: str
    crop_name: str | None
    status: str
    check_result: dict[str, Any]
    verify_code: str | None = None
    quantity: str | None = None
    quantity_unit: str | None = None
    # 出库核销进度：证书列表上直接能看出这张证还有多少货没发
    shipped_quantity: str | None = None
    remaining_quantity: str | None = None
    issuer: str | None
    issued_at: datetime | None
    created_at: datetime


class AuditLogRecord(APIModel):
    id: int
    username: str | None
    action: str
    entity_type: str
    entity_id: str | None
    detail_json: dict[str, Any]
    trace_id: str | None
    created_at: datetime


class AlertRecord(APIModel):
    id: int
    base_id: int | None
    alert_type: str
    severity: str
    title: str
    message: str
    entity_type: str
    entity_id: str
    status: str
    resolved_by: str | None
    resolved_at: datetime | None
    created_at: datetime


class WeeklyReport(APIModel):
    period_start: date
    period_end: date
    lots_created: int
    lots_released: int
    blocked_checks: int
    tests_total: int
    tests_failed: int
    certificates_issued: int
    open_tasks: int
    overdue_tasks: int
    ready_documents: int
    open_alerts: int
    completion_rate: float
