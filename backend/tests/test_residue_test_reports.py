from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.business import CropCycle, HarvestLot, Plot, Site
from app.models.system import User
from app.schemas.business import (
    ResidueTestItemCreate,
    ResidueTestReportCreate,
    ResidueTestReportReview,
)
from app.services import residue_test_service


def _seed(db: Session) -> tuple[HarvestLot, User, User]:
    site = Site(base_code="T-01", base_name="检测基地", status=1)
    db.add(site)
    db.flush()
    plot = Plot(base_id=site.id, plot_code="T-A01", name="1号棚", status=1)
    db.add(plot)
    db.flush()
    cycle = CropCycle(
        plot_id=plot.id,
        crop_code="SPINACH",
        crop_name="菠菜",
        season="2026秋",
    )
    db.add(cycle)
    db.flush()
    lot = HarvestLot(
        lot_no="H-TEST-REPORT",
        crop_cycle_id=cycle.id,
        planned_harvest_date=date(2026, 11, 20),
        status="pending_release",
    )
    steward = User(
        username="steward",
        display_name="数据员",
        password_hash="unused",
        role="data_steward",
        base_id=site.id,
        status=1,
    )
    qc = User(
        username="qc",
        display_name="质量员",
        password_hash="unused",
        role="qc",
        base_id=site.id,
        status=1,
    )
    db.add_all([lot, steward, qc])
    db.commit()
    return lot, steward, qc


def test_report_is_not_release_evidence_until_qc_review(monkeypatch) -> None:
    monkeypatch.setattr(
        residue_test_service,
        "_save_attachment",
        lambda filename, content: (filename, "stored-test-report.pdf", len(content)),
    )
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        lot, steward, qc = _seed(db)
        payload = ResidueTestReportCreate(
            report_no="LAB-2026-001",
            lab_name="测试实验室",
            sample_no="SAMPLE-001",
            sampled_at=datetime(2026, 11, 18, 9, 0),
            sampled_by="抽样员",
            sample_location="1号棚",
            reported_at=datetime(2026, 11, 19, 16, 0),
            items=[
                ResidueTestItemCreate(
                    item="吡虫啉",
                    result=Decimal("0.02"),
                    limit_value=Decimal("0.05"),
                    detection_limit=Decimal("0.01"),
                    unit="mg/kg",
                    method="LC-MS/MS",
                )
            ],
        )
        report = residue_test_service.create_report(
            db,
            lot,
            payload,
            steward,
            attachment_filename="report.pdf",
            attachment_content=b"pdf",
        )

        assert report.status == "pending_review"
        assert report.items[0].passed is True
        items, pending, rejected = residue_test_service.test_evidence(db, lot.id)
        assert items == []
        assert pending == 1
        assert rejected == 0

        approved = residue_test_service.review_report(
            db,
            lot,
            residue_test_service.get_report(db, lot.id, report.id),
            ResidueTestReportReview(decision="approve", note="报告与批次一致"),
            qc,
        )
        assert approved.status == "approved"
        assert approved.reviewed_by == "qc"

        items, pending, rejected = residue_test_service.test_evidence(db, lot.id)
        assert len(items) == 1
        assert items[0].passed == 1
        assert pending == 0
        assert rejected == 0


def test_exceeded_item_is_computed_from_limit(monkeypatch) -> None:
    monkeypatch.setattr(
        residue_test_service,
        "_save_attachment",
        lambda filename, content: (filename, "stored-exceeded.pdf", len(content)),
    )
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        lot, steward, qc = _seed(db)
        report = residue_test_service.create_report(
            db,
            lot,
            ResidueTestReportCreate(
                report_no="LAB-2026-002",
                lab_name="测试实验室",
                sample_no="SAMPLE-002",
                items=[
                    ResidueTestItemCreate(
                        item="毒死蜱",
                        result=Decimal("0.10"),
                        limit_value=Decimal("0.05"),
                        detection_limit=Decimal("0.01"),
                        unit="mg/kg",
                    )
                ],
            ),
            steward,
            attachment_filename="exceeded.pdf",
            attachment_content=b"pdf",
        )
        assert report.items[0].passed is False
        residue_test_service.review_report(
            db,
            lot,
            residue_test_service.get_report(db, lot.id, report.id),
            ResidueTestReportReview(decision="approve", note="确认超标"),
            qc,
        )
        items, _, _ = residue_test_service.test_evidence(db, lot.id)
        assert items[0].passed == 0
