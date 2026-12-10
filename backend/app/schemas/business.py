from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import Field, model_validator

from app.schemas.common import APIModel


class SiteOut(APIModel):
    id: int
    base_code: str
    base_name: str
    status: int
    address: str | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    credit_code: str | None = None


class SiteCreate(APIModel):
    base_code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    base_name: str = Field(min_length=2, max_length=100)
    status: int = Field(default=1, ge=0, le=1)
    address: str | None = Field(default=None, max_length=200)
    contact_name: str | None = Field(default=None, max_length=40)
    contact_phone: str | None = Field(default=None, max_length=30)
    credit_code: str | None = Field(default=None, max_length=32)


class SiteUpdate(APIModel):
    base_code: str | None = Field(default=None, min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    base_name: str | None = Field(default=None, min_length=2, max_length=100)
    status: int | None = Field(default=None, ge=0, le=1)
    address: str | None = Field(default=None, max_length=200)
    contact_name: str | None = Field(default=None, max_length=40)
    contact_phone: str | None = Field(default=None, max_length=30)
    credit_code: str | None = Field(default=None, max_length=32)


class PlotOut(APIModel):
    id: int
    base_id: int
    plot_code: str
    name: str
    area_mu: Decimal | None
    status: int


class PlotCreate(APIModel):
    base_id: int
    plot_code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=64)
    area_mu: Decimal | None = Field(default=None, gt=0)
    status: int = Field(default=1, ge=0, le=1)


class PlotUpdate(APIModel):
    plot_code: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    area_mu: Decimal | None = Field(default=None, gt=0)
    status: int | None = Field(default=None, ge=0, le=1)


class CropVarietyProfileCreate(APIModel):
    crop_code: str = Field(min_length=2, max_length=40)
    crop_name: str = Field(min_length=1, max_length=40)
    variety: str = Field(min_length=1, max_length=40)
    cultivation_type: str = Field(
        default="greenhouse",
        pattern=r"^(greenhouse|open_field|both)$",
    )
    maturity_basis: str = Field(
        default="transplant",
        pattern=r"^(sowing|transplant)$",
    )
    maturity_days_min: int = Field(ge=1, le=1000)
    maturity_days_max: int = Field(ge=1, le=1000)
    harvest_type: str = Field(default="single", pattern=r"^(single|continuous)$")
    season: str = Field(default="不限", min_length=1, max_length=40)
    region: str = Field(default="安徽省太和县", min_length=2, max_length=80)
    source_doc: str = Field(min_length=2, max_length=255)
    source_page: str | None = Field(default=None, max_length=40)
    source_version: str = Field(default="v1", min_length=1, max_length=40)
    status: int = Field(default=1, ge=0, le=1)
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def maturity_range_is_valid(self) -> "CropVarietyProfileCreate":
        if self.maturity_days_min > self.maturity_days_max:
            raise ValueError("成熟周期下限不能大于上限")
        return self


class CropVarietyProfileUpdate(CropVarietyProfileCreate):
    pass


class CropVarietyProfileOut(CropVarietyProfileCreate):
    id: int
    created_at: datetime
    updated_at: datetime


class CropCycleCreate(APIModel):
    plot_id: int
    variety_profile_id: int | None = None
    crop_code: str = Field(min_length=2, max_length=40)
    crop_name: str = Field(min_length=1, max_length=40)
    crop_category: str | None = Field(default=None, max_length=20)
    variety: str | None = Field(default=None, max_length=40)
    season: str = Field(min_length=1, max_length=40)
    plant_date: date | None = None
    planned_harvest_date: date | None = None


class CropCycleOut(CropCycleCreate):
    id: int
    created_at: datetime
    plot_code: str | None = None
    plot_name: str | None = None
    base_name: str | None = None


class CropCycleUpdate(APIModel):
    variety_profile_id: int | None = None
    crop_code: str | None = Field(default=None, min_length=2, max_length=40)
    crop_name: str | None = Field(default=None, min_length=1, max_length=40)
    crop_category: str | None = Field(default=None, max_length=20)
    variety: str | None = Field(default=None, max_length=40)
    season: str | None = Field(default=None, min_length=1, max_length=40)
    plant_date: date | None = None
    planned_harvest_date: date | None = None


class RegistrationCreate(APIModel):
    registration_no: str = Field(min_length=5, max_length=40)
    pesticide_name: str = Field(min_length=1, max_length=100)
    label_version: str = Field(min_length=1, max_length=20)
    effective_from: date
    effective_to: date | None = None
    revoked_at: date | None = None
    approved_crops: list[str] = Field(default_factory=list)
    phi_days_by_crop: dict[str, int] = Field(default_factory=dict)
    max_times_per_season: int | None = Field(default=None, ge=1)
    max_dose_per_mu: Decimal | None = Field(default=None, gt=0)
    dose_unit: str | None = Field(default=None, max_length=20)
    clause_text: str | None = None
    source: str | None = None


class RegistrationOut(RegistrationCreate):
    id: int
    created_at: datetime


class RegistrationUpdate(RegistrationCreate):
    pass


class RegistrationRevoke(APIModel):
    revoked_at: date
    reason: str = Field(min_length=2, max_length=500)


class SprayItemCreate(APIModel):
    reg_no_confirmed: str | None = Field(default=None, max_length=40)
    dose: Decimal | None = Field(default=None, ge=0)
    dose_unit: str | None = Field(default=None, max_length=20)


class SprayEventCreate(APIModel):
    crop_cycle_id: int
    spray_date: date | None = None
    raw_text: str = Field(min_length=2, max_length=5000)
    operator: str | None = Field(default=None, max_length=40)
    items: list[SprayItemCreate] = Field(default_factory=list)


class SprayItemOut(APIModel):
    id: int
    reg_no_confirmed: str | None
    reg_snapshot_id: int | None
    dose: Decimal | None
    dose_unit: str | None
    status: str


class SprayEventOut(APIModel):
    id: int
    crop_cycle_id: int
    spray_date: date | None
    raw_text: str
    operator: str | None
    status: str
    created_at: datetime
    items: list[SprayItemOut] = Field(default_factory=list)


class HarvestLotCreate(APIModel):
    lot_no: str = Field(min_length=4, max_length=32, pattern=r"^[A-Za-z0-9-]+$")
    crop_cycle_id: int
    planned_harvest_date: date
    quantity: Decimal | None = Field(default=None, ge=0)
    quantity_unit: str = Field(default="公斤", max_length=10)


class HarvestLotFromForecastCreate(APIModel):
    cycle_id: int
    planned_harvest_date: date | None = None
    quantity: Decimal | None = Field(default=None, ge=0)
    quantity_unit: str = Field(default="公斤", max_length=10)


class HarvestLotUpdate(APIModel):
    planned_harvest_date: date | None = None
    actual_harvest_date: date | None = None
    quantity: Decimal | None = Field(default=None, ge=0)
    quantity_unit: str | None = Field(default=None, max_length=10)


class CheckIssue(APIModel):
    code: str
    severity: str
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class CheckRunOut(APIModel):
    id: int
    lot_id: int
    input_hash: str
    gate_status: str
    issues_json: list[dict[str, Any]]
    evidence_json: dict[str, Any]
    engine_version: str
    rule_version: str
    created_at: datetime


class HarvestLotOut(APIModel):
    id: int
    lot_no: str
    crop_cycle_id: int
    planned_harvest_date: date
    actual_harvest_date: date | None
    quantity: Decimal | None = None
    quantity_unit: str = "公斤"
    status: str
    latest_check_run_id: int | None
    release_by: str | None
    released_at: datetime | None
    created_by: str | None
    created_at: datetime
    updated_at: datetime
    crop_name: str | None = None
    plot_code: str | None = None
    plot_name: str | None = None
    base_name: str | None = None
    latest_check: CheckRunOut | None = None


class LotCycleContext(APIModel):
    id: int
    plot_id: int
    crop_code: str
    crop_name: str
    crop_category: str | None = None
    variety: str | None = None
    season: str
    plant_date: date | None = None
    planned_harvest_date: date | None = None
    plot_code: str | None = None
    plot_name: str | None = None
    base_code: str | None = None
    base_name: str | None = None


class LotStatusLogOut(APIModel):
    id: int
    from_status: str | None
    to_status: str
    reason: str | None
    operator: str | None
    created_at: datetime


class LotWorkbenchSummary(APIModel):
    spray_count: int
    test_count: int
    failed_test_count: int
    test_report_count: int = 0
    pending_test_report_count: int = 0
    approved_test_report_count: int = 0
    open_task_count: int
    certificate_no: str | None = None
    latest_check_status: str | None = None
    next_action: str
    # 出库进度：证面数量决定能出多少，已出库与剩余量决定下一步还能不能发车
    certificate_quantity: Decimal | None = None
    shipped_quantity: Decimal = Decimal("0")
    remaining_quantity: Decimal | None = None
    shipment_count: int = 0
    consignee_count: int = 0


class LotDecisionRequest(APIModel):
    action: str = Field(pattern=r"^(release|suspend|cancel)$")
    reason: str | None = Field(default=None, max_length=500)
    signature: str | None = Field(default=None, max_length=100)
    # 放行时必须落定实际采收日：安全间隔期要按真实采收日复核
    actual_harvest_date: date | None = None

    @model_validator(mode="after")
    def release_requires_signature(self) -> "LotDecisionRequest":
        if self.action == "release" and not self.signature:
            raise ValueError("人工放行必须签字")
        return self


class ResidueTestCreate(APIModel):
    tested_at: date | None = None
    item: str = Field(min_length=1, max_length=40)
    result: Decimal | None = Field(default=None, ge=0)
    limit_value: Decimal | None = Field(default=None, ge=0)
    unit: str | None = Field(default=None, max_length=20)
    passed: bool
    source: str | None = Field(default=None, max_length=20)
    report_no: str | None = Field(default=None, max_length=64)


class ResidueTestOut(ResidueTestCreate):
    id: int
    report_id: int | None = None
    lot_id: int
    detection_limit: Decimal | None = None
    below_detection: bool = False
    method: str | None = None
    created_at: datetime


class ResidueTestItemCreate(APIModel):
    item: str = Field(min_length=1, max_length=80)
    result: Decimal | None = Field(default=None, ge=0)
    limit_value: Decimal = Field(gt=0)
    detection_limit: Decimal | None = Field(default=None, ge=0)
    unit: str = Field(min_length=1, max_length=20)
    below_detection: bool = False
    method: str | None = Field(default=None, max_length=120)


class ResidueTestReportCreate(APIModel):
    report_no: str = Field(min_length=1, max_length=64)
    lab_name: str | None = Field(default=None, max_length=120)
    sample_no: str = Field(min_length=1, max_length=64)
    sampled_at: datetime | None = None
    sampled_by: str | None = Field(default=None, max_length=80)
    sample_location: str | None = Field(default=None, max_length=120)
    sampling_method: str | None = Field(default=None, max_length=120)
    received_at: datetime | None = None
    reported_at: datetime | None = None
    source_type: str = Field(default="lab", pattern=r"^(lab|rapid)$")
    remarks: str | None = Field(default=None, max_length=2000)
    items: list[ResidueTestItemCreate] = Field(min_length=1)


class ResidueTestReportReview(APIModel):
    decision: str = Field(pattern=r"^(approve|reject)$")
    note: str | None = Field(default=None, max_length=1000)


class ResidueTestReportOut(APIModel):
    id: int
    lot_id: int
    report_no: str
    lab_name: str | None
    sample_no: str
    sampled_at: datetime | None
    sampled_by: str | None
    sample_location: str | None
    sampling_method: str | None
    received_at: datetime | None
    reported_at: datetime | None
    source_type: str
    attachment_name: str | None = None
    attachment_download_path: str | None = None
    remarks: str | None
    status: str
    submitted_by: str | None
    submitted_at: datetime
    reviewed_by: str | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime
    items: list[ResidueTestOut] = Field(default_factory=list)


class CorrectiveTaskCreate(APIModel):
    check_run_id: int
    issue_code: str = Field(min_length=2, max_length=40)
    disposition_type: str = Field(min_length=2, max_length=30)
    description: str = Field(min_length=2, max_length=5000)
    assignee_id: int | None = None
    due_date: date | None = None


class CorrectiveTaskClose(APIModel):
    evidence: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=1000)


class CorrectiveTaskStart(APIModel):
    note: str | None = Field(default=None, max_length=1000)


class CorrectiveTaskSubmit(APIModel):
    result: str = Field(min_length=2, max_length=5000)
    evidence: dict[str, Any] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=1000)


class CorrectiveTaskReview(APIModel):
    decision: str = Field(pattern=r"^(approve|return)$")
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def return_requires_note(self) -> "CorrectiveTaskReview":
        if self.decision == "return" and not (self.note or "").strip():
            raise ValueError("退回任务必须填写原因")
        return self


class CorrectiveTaskOut(APIModel):
    id: int
    lot_id: int
    check_run_id: int
    issue_code: str
    disposition_type: str
    description: str
    assignee_id: int | None
    assignee_name: str | None = None
    assignee_role: str | None = None
    due_date: date | None
    status: str
    handling_result: str | None = None
    submitted_by: str | None = None
    submitted_at: datetime | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    evidence_json: dict[str, Any]
    closed_by: str | None
    closed_at: datetime | None
    created_at: datetime


class CertificateEvaluateResponse(APIModel):
    eligible: bool
    reasons: list[str]


class CertificateOut(APIModel):
    id: int
    cert_no: str
    lot_id: int
    status: str
    check_result: dict[str, Any]
    snapshot_json: dict[str, Any] = {}
    verify_code: str | None = None
    issuer: str | None
    issued_at: datetime | None
    created_at: datetime


class LotWorkbenchOut(APIModel):
    lot: HarvestLotOut
    cycle: LotCycleContext
    sprays: list[SprayEventOut]
    registrations: list[RegistrationOut]
    tests: list[ResidueTestOut]
    test_reports: list[ResidueTestReportOut]
    corrective_tasks: list[CorrectiveTaskOut]
    check_history: list[CheckRunOut]
    certificates: list[CertificateOut]
    status_logs: list[LotStatusLogOut]
    summary: LotWorkbenchSummary


class DashboardSummary(APIModel):
    lots_total: int
    pending_release: int
    blocked_runs: int
    documents_total: int
    documents_ready: int
    chunks_total: int
    agent_runs_total: int
    recent_lots: list[HarvestLotOut]
    recent_documents: list[dict[str, Any]]
