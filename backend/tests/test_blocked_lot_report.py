from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.tools import list_blocked_harvest_lots
from app.core.database import Base
from app.models.business import CheckRun, CorrectiveTask, CropCycle, HarvestLot, Plot, Site
from app.models.system import User


def test_blocked_lot_report_aggregates_reason_tasks_and_owner() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(base_code="T01", base_name="阻断测试基地", status=1)
        db.add(site)
        db.flush()
        plot = Plot(
            base_id=site.id,
            plot_code="D01",
            name="测试棚",
            status=1,
        )
        db.add(plot)
        db.flush()
        operator = User(
            username="operator",
            display_name="生产统计员",
            password_hash="unused",
            role="operator",
            base_id=site.id,
            status=1,
        )
        qc = User(
            username="qc",
            display_name="质量放行员",
            password_hash="unused",
            role="qc",
            base_id=site.id,
            status=1,
        )
        db.add_all([operator, qc])
        db.flush()
        cycle = CropCycle(
            plot_id=plot.id,
            crop_code="PEPPER",
            crop_name="辣椒",
            season="测试",
            planned_harvest_date=date(2026, 11, 19),
        )
        db.add(cycle)
        db.flush()
        lot = HarvestLot(
            lot_no="H-BLOCKED-001",
            crop_cycle_id=cycle.id,
            planned_harvest_date=date(2026, 11, 19),
            status="pending_release",
        )
        db.add(lot)
        db.flush()
        check = CheckRun(
            lot_id=lot.id,
            input_hash="d" * 64,
            gate_status="blocked",
            issues_json=[
                {
                    "code": "PHI_NOT_SATISFIED",
                    "severity": "blocked",
                    "message": "计划采收日早于安全间隔期结束日",
                }
            ],
            evidence_json={},
        )
        db.add(check)
        db.flush()
        lot.latest_check_run_id = check.id
        db.add(
            CorrectiveTask(
                lot_id=lot.id,
                check_run_id=check.id,
                issue_code="PHI_NOT_SATISFIED",
                disposition_type="delay",
                description="延期采收",
                assignee_id=operator.id,
                due_date=date(2026, 11, 18),
                status="open",
            )
        )
        db.commit()

        result = list_blocked_harvest_lots(
            db,
            qc,
            {"month": "2026-11"},
        )
        data = result["data"]
        assert data["mode"] == "blocked_lot_report"
        assert data["count"] == 1
        assert data["items"][0]["lot_no"] == "H-BLOCKED-001"
        assert data["items"][0]["open_task_count"] == 1
        assert "operator" in data["items"][0]["required_roles"]
        assert "安全间隔期" in data["items"][0]["blocker_reason"]
