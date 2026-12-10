from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CHAR,
    DATE,
    DATETIME,
    DECIMAL,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.mixins import TimestampMixin, utcnow


class Site(Base):
    __tablename__ = "t_base"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    base_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    base_name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[int] = mapped_column(TINYINT, default=1, nullable=False)
    # 合格证需要承诺主体信息：产地、生产者、联系方式、统一社会信用代码
    address: Mapped[str | None] = mapped_column(String(200))
    contact_name: Mapped[str | None] = mapped_column(String(40))
    contact_phone: Mapped[str | None] = mapped_column(String(30))
    credit_code: Mapped[str | None] = mapped_column(String(32))


class Plot(Base):
    __tablename__ = "t_plot"
    __table_args__ = (UniqueConstraint("base_id", "plot_code", name="uq_plot_base_code"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    base_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_base.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plot_code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    area_mu: Mapped[Decimal | None] = mapped_column(DECIMAL(10, 2))
    status: Mapped[int] = mapped_column(TINYINT, default=1, nullable=False)

    base: Mapped[Site] = relationship()


class CropVarietyProfile(Base):
    """作物品种成熟周期主数据，供多个茬口复用。"""

    __tablename__ = "t_crop_variety_profile"
    __table_args__ = (
        UniqueConstraint(
            "crop_code",
            "variety",
            "cultivation_type",
            "season",
            "region",
            "source_version",
            name="uq_crop_variety_profile",
        ),
        Index("ix_crop_variety_profile_crop", "crop_code", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    crop_code: Mapped[str] = mapped_column(String(40), nullable=False)
    crop_name: Mapped[str] = mapped_column(String(40), nullable=False)
    variety: Mapped[str] = mapped_column(String(40), nullable=False)
    cultivation_type: Mapped[str] = mapped_column(
        String(20), default="greenhouse", nullable=False
    )
    maturity_basis: Mapped[str] = mapped_column(
        String(20), default="transplant", nullable=False
    )
    maturity_days_min: Mapped[int] = mapped_column(Integer, nullable=False)
    maturity_days_max: Mapped[int] = mapped_column(Integer, nullable=False)
    harvest_type: Mapped[str] = mapped_column(
        String(20), default="single", nullable=False
    )
    season: Mapped[str] = mapped_column(String(40), default="不限", nullable=False)
    region: Mapped[str] = mapped_column(
        String(80), default="安徽省太和县", nullable=False
    )
    source_doc: Mapped[str] = mapped_column(String(255), nullable=False)
    source_page: Mapped[str | None] = mapped_column(String(40))
    source_version: Mapped[str] = mapped_column(
        String(40), default="v1", nullable=False
    )
    status: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


class CropCycle(Base):
    __tablename__ = "t_crop_cycle"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    plot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_plot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    variety_profile_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("t_crop_variety_profile.id", ondelete="RESTRICT"),
        index=True,
    )
    crop_code: Mapped[str] = mapped_column(String(40), nullable=False)
    crop_name: Mapped[str] = mapped_column(String(40), nullable=False)
    crop_category: Mapped[str | None] = mapped_column(String(20))
    variety: Mapped[str | None] = mapped_column(String(40))
    season: Mapped[str] = mapped_column(String(40), nullable=False)
    plant_date: Mapped[date | None] = mapped_column(DATE)
    planned_harvest_date: Mapped[date | None] = mapped_column(DATE)
    # 兼容旧数据；方案 B 后预测只读取 variety_profile，不再使用这三个字段。
    maturity_days_min: Mapped[int | None] = mapped_column(Integer)
    maturity_days_max: Mapped[int | None] = mapped_column(Integer)
    maturity_source: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    plot: Mapped[Plot] = relationship()
    variety_profile: Mapped[CropVarietyProfile | None] = relationship()


class PesticideRegistration(Base):
    __tablename__ = "t_pesticide_reg"
    __table_args__ = (
        UniqueConstraint(
            "registration_no",
            "label_version",
            "effective_from",
            name="uq_registration_version",
        ),
        Index("ix_registration_lookup", "registration_no", "effective_from", "effective_to"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    registration_no: Mapped[str] = mapped_column(String(40), nullable=False)
    pesticide_name: Mapped[str] = mapped_column(String(100), nullable=False)
    label_version: Mapped[str] = mapped_column(String(20), nullable=False)
    effective_from: Mapped[date] = mapped_column(DATE, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(DATE)
    revoked_at: Mapped[date | None] = mapped_column(DATE)
    approved_crops: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    phi_days_by_crop: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    max_times_per_season: Mapped[int | None] = mapped_column(Integer)
    max_dose_per_mu: Mapped[Decimal | None] = mapped_column(DECIMAL(10, 2))
    dose_unit: Mapped[str | None] = mapped_column(String(20))
    clause_text: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(255))
    doc_hash: Mapped[str | None] = mapped_column(CHAR(64))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)


class SprayEvent(Base):
    __tablename__ = "t_spray_event"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    crop_cycle_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_crop_cycle.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    spray_date: Mapped[date | None] = mapped_column(DATE)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    operator: Mapped[str | None] = mapped_column(String(40))
    confirmed_by: Mapped[str | None] = mapped_column(String(40))
    confirmed_at: Mapped[datetime | None] = mapped_column(DATETIME)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    cycle: Mapped[CropCycle] = relationship()
    items: Mapped[list["SprayItem"]] = relationship(
        back_populates="event",
        cascade="all, delete-orphan",
    )


class SprayItem(Base):
    __tablename__ = "t_spray_item"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    spray_event_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_spray_event.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reg_no_confirmed: Mapped[str | None] = mapped_column(String(40))
    reg_snapshot_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("t_pesticide_reg.id", ondelete="RESTRICT"),
    )
    dose: Mapped[Decimal | None] = mapped_column(DECIMAL(10, 2))
    dose_unit: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    confirmed_by: Mapped[str | None] = mapped_column(String(40))
    confirmed_at: Mapped[datetime | None] = mapped_column(DATETIME)

    event: Mapped[SprayEvent] = relationship(back_populates="items")
    registration: Mapped[PesticideRegistration | None] = relationship()


class HarvestLot(Base):
    __tablename__ = "t_harvest_lot"
    __table_args__ = (Index("ix_lot_status_date", "status", "planned_harvest_date"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    lot_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    crop_cycle_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_crop_cycle.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    planned_harvest_date: Mapped[date] = mapped_column(DATE, nullable=False)
    actual_harvest_date: Mapped[date | None] = mapped_column(DATE)
    # 合格证必须载明数量，没有数量的证在现实里开不出来
    quantity: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2))
    quantity_unit: Mapped[str] = mapped_column(String(10), default="公斤", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="planned", nullable=False)
    latest_check_run_id: Mapped[int | None] = mapped_column(BigInteger)
    release_by: Mapped[str | None] = mapped_column(String(40))
    released_at: Mapped[datetime | None] = mapped_column(DATETIME)
    created_by: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    cycle: Mapped[CropCycle] = relationship()


class CheckRun(Base):
    __tablename__ = "t_check_run"
    __table_args__ = (Index("ix_check_run_lot_hash", "lot_id", "input_hash"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    lot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_harvest_lot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    input_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    gate_status: Mapped[str] = mapped_column(String(20), nullable=False)
    issues_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    engine_version: Mapped[str] = mapped_column(String(40), default="1.0.0", nullable=False)
    rule_version: Mapped[str] = mapped_column(String(40), default="2026.1", nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)


class CorrectiveTask(Base):
    __tablename__ = "t_corrective_task"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    lot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_harvest_lot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    check_run_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_check_run.id", ondelete="RESTRICT"),
        nullable=False,
    )
    issue_code: Mapped[str] = mapped_column(String(40), nullable=False)
    disposition_type: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    assignee_id: Mapped[int | None] = mapped_column(BigInteger)
    due_date: Mapped[date | None] = mapped_column(DATE)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    handling_result: Mapped[str | None] = mapped_column(Text)
    submitted_by: Mapped[str | None] = mapped_column(String(40))
    submitted_at: Mapped[datetime | None] = mapped_column(DATETIME)
    reviewed_by: Mapped[str | None] = mapped_column(String(40))
    reviewed_at: Mapped[datetime | None] = mapped_column(DATETIME)
    review_note: Mapped[str | None] = mapped_column(Text)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    closed_by: Mapped[str | None] = mapped_column(String(40))
    closed_at: Mapped[datetime | None] = mapped_column(DATETIME)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    assignee: Mapped["User | None"] = relationship(
        "User",
        primaryjoin="CorrectiveTask.assignee_id == User.id",
        foreign_keys=[assignee_id],
        viewonly=True,
        lazy="joined",
    )

    @property
    def assignee_name(self) -> str | None:
        if self.assignee is None:
            return None
        return self.assignee.display_name or self.assignee.username

    @property
    def assignee_role(self) -> str | None:
        return self.assignee.role if self.assignee is not None else None


class ResidueTest(Base):
    __tablename__ = "t_residue_test"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    report_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("t_residue_test_report.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    lot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_harvest_lot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    tested_at: Mapped[date | None] = mapped_column(DATE)
    item: Mapped[str] = mapped_column(String(40), nullable=False)
    result: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 4))
    limit_value: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 4))
    detection_limit: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 4))
    unit: Mapped[str | None] = mapped_column(String(20))
    passed: Mapped[int | None] = mapped_column(TINYINT)
    below_detection: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)
    method: Mapped[str | None] = mapped_column(String(120))
    source: Mapped[str | None] = mapped_column(String(20))
    report_no: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    report: Mapped["ResidueTestReport | None"] = relationship(back_populates="items")


class ResidueTestReport(Base):
    """实验室/快检报告主表，一条报告包含多个农药检测项目。"""

    __tablename__ = "t_residue_test_report"
    __table_args__ = (
        UniqueConstraint("lab_name", "report_no", name="uq_residue_report_lab_no"),
        Index("ix_residue_report_lot_status", "lot_id", "status"),
        Index("ix_residue_report_sample", "sample_no"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    lot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_harvest_lot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    report_no: Mapped[str] = mapped_column(String(64), nullable=False)
    lab_name: Mapped[str | None] = mapped_column(String(120))
    sample_no: Mapped[str] = mapped_column(String(64), nullable=False)
    sampled_at: Mapped[datetime | None] = mapped_column(DATETIME)
    sampled_by: Mapped[str | None] = mapped_column(String(80))
    sample_location: Mapped[str | None] = mapped_column(String(120))
    sampling_method: Mapped[str | None] = mapped_column(String(120))
    received_at: Mapped[datetime | None] = mapped_column(DATETIME)
    reported_at: Mapped[datetime | None] = mapped_column(DATETIME)
    source_type: Mapped[str] = mapped_column(String(20), default="lab", nullable=False)
    attachment_name: Mapped[str | None] = mapped_column(String(255))
    attachment_path: Mapped[str | None] = mapped_column(String(500))
    attachment_size: Mapped[int | None] = mapped_column(Integer)
    remarks: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default="pending_review", nullable=False
    )
    submitted_by: Mapped[str | None] = mapped_column(String(50))
    submitted_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(50))
    reviewed_at: Mapped[datetime | None] = mapped_column(DATETIME)
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    items: Mapped[list[ResidueTest]] = relationship(
        back_populates="report",
        cascade="all, delete-orphan",
    )


class Certificate(Base):
    __tablename__ = "t_certificate"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    cert_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    lot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_harvest_lot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    check_result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    # 证面要素开证时点快照：主体、产品、数量、检测摘要、承诺声明
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    # 防伪码，二维码指向公开查询页，扫码可验真
    verify_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    issuer: Mapped[str | None] = mapped_column(String(40))
    issued_at: Mapped[datetime | None] = mapped_column(DATETIME)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)


class ShipmentRecord(Base):
    """出库去向登记：把「证—货—去向」接成一条闭环。

    合格证只回答「能不能出」，回答不了「出了多少、发给谁、去了哪」。
    监管核查、市场索证、召回追溯问的都是后两个问题，所以每张证后面
    必须能挂出库单，且累计出库量不能超过证面数量。
    """

    __tablename__ = "t_shipment"
    __table_args__ = (
        Index("ix_shipment_cert_status", "certificate_id", "status"),
        Index("ix_shipment_date_status", "shipped_at", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    shipment_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    certificate_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_certificate.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    lot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_harvest_lot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    shipped_at: Mapped[date] = mapped_column(DATE, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(DECIMAL(12, 2), nullable=False)
    quantity_unit: Mapped[str] = mapped_column(String(10), default="公斤", nullable=False)
    # 收货方：名称 + 类型 + 联系人，缺一不可追溯
    consignee_name: Mapped[str] = mapped_column(String(120), nullable=False)
    consignee_type: Mapped[str] = mapped_column(String(20), default="other", nullable=False)
    consignee_contact: Mapped[str | None] = mapped_column(String(40))
    consignee_phone: Mapped[str | None] = mapped_column(String(30))
    destination: Mapped[str | None] = mapped_column(String(200))
    transport_no: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="shipped", nullable=False)
    voided_reason: Mapped[str | None] = mapped_column(String(255))
    voided_by: Mapped[str | None] = mapped_column(String(40))
    voided_at: Mapped[datetime | None] = mapped_column(DATETIME)
    operator: Mapped[str | None] = mapped_column(String(40))
    remark: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    certificate: Mapped[Certificate] = relationship()
    lot: Mapped[HarvestLot] = relationship()


class AuditLog(Base):
    __tablename__ = "t_audit_log"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    username: Mapped[str | None] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)


class Alert(Base):
    __tablename__ = "t_alert"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_alert_dedupe"),
        Index("ix_alert_status_severity", "status", "severity", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    base_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("t_base.id", ondelete="SET NULL"),
    )
    alert_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)
    resolved_by: Mapped[str | None] = mapped_column(String(50))
    resolved_at: Mapped[datetime | None] = mapped_column(DATETIME)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)


class LotStatusLog(Base):
    __tablename__ = "t_lot_status_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    lot_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_harvest_lot.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255))
    operator: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
