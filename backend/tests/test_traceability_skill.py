from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.router_agent import (
    _render_traceability_markdown,
    _traceability_arguments,
)
from app.agents.tools import build_traceability_dossier
from app.core.database import Base
from app.models.business import (
    Certificate,
    CheckRun,
    CropCycle,
    HarvestLot,
    Plot,
    ResidueTest,
    ResidueTestReport,
    ShipmentRecord,
    Site,
)
from app.models.system import User


def test_traceability_dossier_collects_customer_evidence_and_shipments() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(
            base_code="TRACE-01",
            base_name="追溯测试基地",
            status=1,
            address="安徽省太和县",
        )
        db.add(site)
        db.flush()
        plot = Plot(
            base_id=site.id,
            plot_code="D01",
            name="追溯棚",
            status=1,
        )
        db.add(plot)
        db.flush()
        cycle = CropCycle(
            plot_id=plot.id,
            crop_code="TOMATO",
            crop_name="番茄",
            variety="测试品种",
            season="测试",
            planned_harvest_date=date(2026, 11, 20),
        )
        db.add(cycle)
        db.flush()
        lot = HarvestLot(
            lot_no="H-20261120-TRACE",
            crop_cycle_id=cycle.id,
            planned_harvest_date=date(2026, 11, 20),
            actual_harvest_date=date(2026, 11, 19),
            quantity=Decimal("100.00"),
            quantity_unit="公斤",
            status="released",
        )
        db.add(lot)
        db.flush()
        check = CheckRun(
            lot_id=lot.id,
            input_hash="c" * 64,
            gate_status="allowed",
            issues_json=[],
            evidence_json={},
        )
        db.add(check)
        db.flush()
        report = ResidueTestReport(
            lot_id=lot.id,
            report_no="RPT-TRACE-001",
            lab_name="测试实验室",
            sample_no="SP-TRACE-001",
            sampled_at=datetime(2026, 11, 17, 8, 0),
            reported_at=datetime(2026, 11, 18, 10, 0),
            source_type="lab",
            status="approved",
            submitted_by="data_steward",
            reviewed_by="qc",
            reviewed_at=datetime(2026, 11, 18, 12, 0),
        )
        report.items.append(
            ResidueTest(
                lot_id=lot.id,
                tested_at=date(2026, 11, 18),
                item="吡虫啉",
                result=Decimal("0.02"),
                limit_value=Decimal("0.50"),
                unit="mg/kg",
                passed=1,
                report_no=report.report_no,
            )
        )
        db.add(report)
        certificate = Certificate(
            cert_no="QC-20261119-TRACE",
            lot_id=lot.id,
            status="issued",
            check_result={"gate_status": "allowed"},
            snapshot_json={"quantity": "100.00"},
            verify_code="VERIFY-TRACE",
            issuer="qc",
            issued_at=datetime(2026, 11, 19, 15, 0),
        )
        db.add(certificate)
        db.flush()
        db.add(
            ShipmentRecord(
                shipment_no="SH-20261119-TRACE",
                certificate_id=certificate.id,
                lot_id=lot.id,
                shipped_at=date(2026, 11, 19),
                quantity=Decimal("40.00"),
                quantity_unit="公斤",
                consignee_name="测试商超",
                consignee_type="supermarket",
                destination="合肥",
                status="shipped",
            )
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

        result = build_traceability_dossier(
            db,
            user,
            {"cert_no": "QC-20261119-TRACE", "customer_name": "测试商超"},
        )
        data = result["data"]
        assert data["mode"] == "traceability_dossier"
        assert data["customer_ready"] is True
        assert data["customer_dossier"]["certificate"]["verify_code"] == "VERIFY-TRACE"
        assert data["customer_dossier"]["shipments"][0]["consignee_name"] == "测试商超"
        markdown = _render_traceability_markdown(data)
        assert "# 客户索证与追溯材料" in markdown
        assert "QC-20261119-TRACE" in markdown
        assert "测试商超" in markdown
        assert "内部核验信息" not in markdown
        assert "工作人员账号" not in markdown


def test_traceability_arguments_extract_certificate_and_customer() -> None:
    args = _traceability_arguments(
        "客户索证：合格证 QC-20261111-A14B90 的追溯材料，客户为测试商超"
    )
    assert args["cert_no"] == "QC-20261111-A14B90"
    assert args["customer_name"] == "测试商超"
