from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.tools import verify_test_reports
from app.core.database import Base
from app.models.business import (
    CheckRun,
    CropCycle,
    HarvestLot,
    PesticideRegistration,
    Plot,
    ResidueTest,
    ResidueTestReport,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User


def _report(
    lot_id: int,
    report_no: str,
    sample_no: str,
    sampled_at: datetime,
    status: str,
) -> ResidueTestReport:
    report = ResidueTestReport(
        lot_id=lot_id,
        report_no=report_no,
        lab_name="测试实验室",
        sample_no=sample_no,
        sampled_at=sampled_at,
        reported_at=sampled_at.replace(hour=16),
        source_type="lab",
        attachment_name=f"{report_no}.pdf",
        attachment_path=f"{report_no}.pdf",
        attachment_size=1024,
        status=status,
        submitted_by="data_steward",
        submitted_at=sampled_at.replace(hour=17),
        created_at=sampled_at.replace(hour=18),
    )
    report.items.append(
        ResidueTest(
            lot_id=lot_id,
            tested_at=sampled_at.date(),
            item="吡虫啉",
            result=Decimal("0.02"),
            limit_value=Decimal("0.50"),
            unit="mg/kg",
            passed=1,
            report_no=report_no,
        )
    )
    return report


def test_multi_report_verification_checks_dates_and_pending_status() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(base_code="T-01", base_name="测试基地", status=1)
        db.add(site)
        db.flush()
        plot = Plot(
            base_id=site.id,
            plot_code="T01",
            name="测试棚",
            status=1,
        )
        db.add(plot)
        db.flush()
        cycle = CropCycle(
            plot_id=plot.id,
            crop_code="TOMATO",
            crop_name="番茄",
            season="测试",
            planned_harvest_date=date(2026, 11, 20),
        )
        db.add(cycle)
        db.flush()
        lot = HarvestLot(
            lot_no="H-20261120-REPORT",
            crop_cycle_id=cycle.id,
            planned_harvest_date=date(2026, 11, 20),
            status="pending_release",
        )
        db.add(lot)
        db.flush()
        registration = PesticideRegistration(
            registration_no="PD-TEST-REPORT",
            pesticide_name="吡虫啉",
            label_version="v1",
            effective_from=date(2026, 1, 1),
            approved_crops=["TOMATO"],
            phi_days_by_crop={"TOMATO": 7},
        )
        db.add(registration)
        db.flush()
        spray = SprayEvent(
            crop_cycle_id=cycle.id,
            spray_date=date(2026, 11, 8),
            raw_text="最近一次用药",
            status="confirmed",
        )
        spray.items.append(
            SprayItem(
                reg_no_confirmed=registration.registration_no,
                reg_snapshot_id=registration.id,
                dose=Decimal("20.00"),
                dose_unit="ml/亩",
                status="confirmed",
            )
        )
        db.add(spray)
        check = CheckRun(
            lot_id=lot.id,
            input_hash="b" * 64,
            gate_status="undecidable",
            issues_json=[{"code": "RESIDUE_REPORT_PENDING_REVIEW"}],
            evidence_json={},
            created_at=datetime(2026, 11, 9, 9, 0),
        )
        db.add(check)
        db.add_all(
            [
                _report(
                    lot.id,
                    "DEMO-RPT-PRE",
                    "SP-PRE",
                    datetime(2026, 11, 7, 8, 0),
                    "approved",
                ),
                _report(
                    lot.id,
                    "DEMO-RPT-LAB",
                    "SP-LAB",
                    datetime(2026, 11, 10, 8, 0),
                    "pending_review",
                ),
            ]
        )
        user = User(
            username="qc",
            display_name="质量放行员",
            password_hash="unused",
            role="qc",
            base_id=site.id,
            status=1,
        )
        db.add(user)
        db.commit()

        result = verify_test_reports(
            db,
            user,
            {"lot_no": "H-20261120-REPORT"},
        )
        data = result["data"]
        codes = {issue["code"] for issue in data["issues"]}
        assert data["report_count"] == 2
        assert data["batches"][0]["multi_report"] is True
        assert data["batches"][0]["pending_count"] == 1
        assert "REPORT_PENDING_REVIEW" in codes
        assert "HISTORICAL_REPORT_PREDATES_SPRAY" in codes
        assert "CHECK_STALE_AFTER_REPORT_INGEST" in codes
        assert data["batch_count"] == 1
