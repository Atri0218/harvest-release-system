from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.business import (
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
from app.services.lot_workbench_service import build_lot_workbench


def test_lot_workbench_aggregates_full_batch_evidence() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(base_code="W-01", base_name="工作台基地", status=1)
        plot = Plot(base_id=1, plot_code="W-A01", name="1号棚", status=1)
        cycle = CropCycle(
            plot_id=1,
            crop_code="CUCUMBER",
            crop_name="黄瓜",
            season="2026秋",
            planned_harvest_date=date(2026, 11, 12),
        )
        registration = PesticideRegistration(
            registration_no="PD-W-001",
            pesticide_name="测试药剂",
            label_version="V1",
            effective_from=date(2026, 1, 1),
            approved_crops=["CUCUMBER"],
            phi_days_by_crop={"CUCUMBER": 3},
            max_dose_per_mu=Decimal("30"),
            dose_unit="ml/亩",
        )
        db.add_all([site, plot, cycle, registration])
        db.flush()
        event = SprayEvent(
            crop_cycle_id=cycle.id,
            spray_date=date(2026, 11, 8),
            raw_text="测试施药",
            operator="operator",
            status="confirmed",
        )
        event.items.append(
            SprayItem(
                reg_no_confirmed=registration.registration_no,
                reg_snapshot_id=registration.id,
                dose=Decimal("20"),
                dose_unit="ml/亩",
                status="confirmed",
            )
        )
        lot = HarvestLot(
            lot_no="H-W-001",
            crop_cycle_id=cycle.id,
            planned_harvest_date=date(2026, 11, 12),
            status="pending_release",
        )
        user = User(
            username="qc",
            display_name="质量员",
            password_hash="unused",
            role="qc",
            base_id=site.id,
            status=1,
        )
        db.add_all([event, lot, user])
        db.flush()
        check = CheckRun(
            lot_id=lot.id,
            input_hash="b" * 64,
            gate_status="allowed",
            issues_json=[],
            evidence_json={"earliest_allowed_date": "2026-11-11"},
        )
        db.add(check)
        db.flush()
        lot.latest_check_run_id = check.id
        db.add_all(
            [
                ResidueTest(
                    lot_id=lot.id,
                    tested_at=date(2026, 11, 9),
                    item="农药残留",
                    result=Decimal("0.01"),
                    limit_value=Decimal("0.5"),
                    unit="mg/kg",
                    passed=1,
                ),
                CorrectiveTask(
                    lot_id=lot.id,
                    check_run_id=check.id,
                    issue_code="TEST_ISSUE",
                    disposition_type="manual_review",
                    description="测试问题",
                    status="closed",
                    closed_by="qc",
                ),
                LotStatusLog(
                    lot_id=lot.id,
                    from_status="planned",
                    to_status="pending_release",
                    reason="核查完成",
                    operator="qc",
                ),
            ]
        )
        db.commit()

        result = build_lot_workbench(db, lot, user)

        assert result.lot.lot_no == "H-W-001"
        assert result.cycle.base_name == "工作台基地"
        assert len(result.sprays) == 1
        assert len(result.registrations) == 1
        assert len(result.tests) == 1
        assert len(result.check_history) == 1
        assert result.summary.open_task_count == 0
        assert result.summary.next_action == "由 QC 核对证据并签字放行"
