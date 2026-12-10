from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.business import (
    CheckRun,
    CropCycle,
    HarvestLot,
    Plot,
    ResidueTest,
    Site,
)
from app.models.mixins import utcnow
from app.models.system import User
from app.services.release_service import evaluate_certificate, issue_certificate


@compiles(TINYINT, "sqlite")
def _tinyint(_: TINYINT, __: object, **___: object) -> str:
    return "INTEGER"


@compiles(BigInteger, "sqlite")
def _bigint(_: BigInteger, __: object, **___: object) -> str:
    return "INTEGER"


def test_certificate_requires_release_and_passed_tests_then_issues() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(
            base_code="Q-01",
            base_name="质检基地",
            status=1,
            address="测试省测试市测试县测试镇测试村",
            contact_name="质检员",
            contact_phone="13800000000",
        )
        db.add(site)
        db.flush()
        plot = Plot(
            base_id=site.id,
            plot_code="Q-A01",
            name="质检棚",
            status=1,
        )
        db.add(plot)
        db.flush()
        cycle = CropCycle(
            plot_id=plot.id,
            crop_code="CUCUMBER",
            crop_name="黄瓜",
            season="测试",
        )
        db.add(cycle)
        db.flush()
        user = User(
            username="qc",
            display_name="质检员",
            password_hash="unused",
            role="qc",
            base_id=site.id,
            status=1,
        )
        db.add(user)
        db.flush()
        lot = HarvestLot(
            lot_no="H-QC-001",
            crop_cycle_id=cycle.id,
            planned_harvest_date=date(2026, 11, 8),
            actual_harvest_date=date(2026, 11, 8),
            quantity=Decimal("320.00"),
            quantity_unit="公斤",
            status="released",
            release_by="qc",
            released_at=utcnow(),
        )
        db.add(lot)
        db.flush()
        check = CheckRun(
            lot_id=lot.id,
            input_hash="a" * 64,
            gate_status="allowed",
            issues_json=[],
            evidence_json={},
        )
        db.add(check)
        db.flush()
        lot.latest_check_run_id = check.id
        db.add(
            ResidueTest(
                lot_id=lot.id,
                tested_at=date(2026, 11, 7),
                item="测试项目",
                result=Decimal("0.01"),
                limit_value=Decimal("0.50"),
                unit="mg/kg",
                passed=1,
            )
        )
        db.commit()

        evaluation = evaluate_certificate(db, lot)
        assert evaluation.eligible is True
        certificate = issue_certificate(db, lot, user)
        assert certificate.status == "issued"
        assert certificate.issuer == "qc"
        # 证面要素必须固化：数量、主体、产地、采收日、检测摘要
        snapshot = certificate.snapshot_json
        assert snapshot["issuer_org"] == "质检基地"
        assert snapshot["origin_place"].endswith("测试村")
        assert snapshot["product_name"] == "黄瓜"
        assert snapshot["quantity"] == "320.00"
        assert snapshot["harvest_date"] == "2026-11-08"
        assert snapshot["test_summary"]["count"] == 1
        assert snapshot["test_summary"]["passed"] is True
        assert len(certificate.verify_code) == 16
        assert evaluate_certificate(db, lot).eligible is False


def test_certificate_blocks_without_quantity_and_origin() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(base_code="Q-02", base_name="缺信息基地", status=1)
        db.add(site)
        db.flush()
        plot = Plot(base_id=site.id, plot_code="Q-A02", name="缺信息棚", status=1)
        db.add(plot)
        db.flush()
        cycle = CropCycle(plot_id=plot.id, crop_code="CUCUMBER", crop_name="黄瓜", season="测试")
        db.add(cycle)
        db.flush()
        lot = HarvestLot(
            lot_no="H-QC-002",
            crop_cycle_id=cycle.id,
            planned_harvest_date=date(2026, 11, 8),
            actual_harvest_date=date(2026, 11, 8),
            status="released",
            release_by="qc",
            released_at=utcnow(),
        )
        db.add(lot)
        db.flush()
        check = CheckRun(
            lot_id=lot.id,
            input_hash="b" * 64,
            gate_status="allowed",
            issues_json=[],
            evidence_json={},
        )
        db.add(check)
        db.flush()
        lot.latest_check_run_id = check.id
        db.add(
            ResidueTest(
                lot_id=lot.id,
                tested_at=date(2026, 11, 7),
                item="测试项目",
                result=Decimal("0.01"),
                limit_value=Decimal("0.50"),
                unit="mg/kg",
                passed=1,
            )
        )
        db.commit()

        reasons = evaluate_certificate(db, lot).reasons
        assert any("数量" in item for item in reasons)
        assert any("产地" in item for item in reasons)
