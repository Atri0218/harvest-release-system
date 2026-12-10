from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.core.exceptions import AppError
from app.models.business import CheckRun, CorrectiveTask, CropCycle, HarvestLot, Plot, Site
from app.models.system import User
from app.schemas.business import (
    CorrectiveTaskReview,
    CorrectiveTaskStart,
    CorrectiveTaskSubmit,
)
from app.services.release_service import (
    review_corrective_task,
    start_corrective_task,
    submit_corrective_task,
)


def _seed(db: Session):
    site = Site(base_code="T01", base_name="测试基地", status=1)
    db.add(site)
    db.flush()
    plot = Plot(
        base_id=site.id,
        plot_code="T01-01",
        name="测试棚",
        area_mu=1,
        status=1,
    )
    db.add(plot)
    db.flush()
    cycle = CropCycle(
        plot_id=plot.id,
        crop_code="TOMATO",
        crop_name="番茄",
        season="测试茬口",
        planned_harvest_date=date(2026, 11, 20),
    )
    db.add(cycle)
    db.flush()
    lot = HarvestLot(
        lot_no="H-TASK-001",
        crop_cycle_id=cycle.id,
        planned_harvest_date=date(2026, 11, 20),
        status="pending_release",
    )
    db.add(lot)
    db.flush()
    check = CheckRun(
        lot_id=lot.id,
        input_hash="a" * 64,
        gate_status="undecidable",
        issues_json=[],
        evidence_json={},
    )
    db.add(check)
    db.flush()
    operator = User(
        username="operator",
        display_name="现场统计员",
        password_hash="unused",
        role="operator",
        base_id=site.id,
        status=1,
    )
    data_steward = User(
        username="data_steward",
        display_name="检测数据员",
        password_hash="unused",
        role="data_steward",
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
    db.add_all([operator, data_steward, qc])
    db.flush()
    task = CorrectiveTask(
        lot_id=lot.id,
        check_run_id=check.id,
        issue_code="RESIDUE_TEST_MISSING",
        disposition_type="add_test",
        description="批次缺少检测报告",
        assignee_id=operator.id,
        due_date=date(2026, 11, 18),
        status="open",
    )
    db.add(task)
    db.commit()
    return task, operator, data_steward, qc


def test_field_result_is_recorded_by_steward_then_reviewed_by_qc() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        task, operator, data_steward, qc = _seed(db)

        with pytest.raises(AppError) as exc:
            start_corrective_task(db, task, CorrectiveTaskStart(), operator)
        assert exc.value.code == "TASK_START_FORBIDDEN"

        started = start_corrective_task(
            db,
            task,
            CorrectiveTaskStart(note="已联系现场人员"),
            data_steward,
        )
        assert started.status == "in_progress"

        submitted = submit_corrective_task(
            db,
            task,
            CorrectiveTaskSubmit(
                result="现场确认样品已重新抽取，检测报告已上传",
                evidence={"report_no": "RPT-TEST-001"},
                note="电话确认后由数据员代录",
            ),
            data_steward,
        )
        assert submitted.status == "submitted"
        assert submitted.submitted_by == "data_steward"
        assert submitted.handling_result.startswith("现场确认")

        with pytest.raises(AppError) as exc:
            review_corrective_task(
                db,
                task,
                CorrectiveTaskReview(decision="approve"),
                data_steward,
            )
        assert exc.value.code == "TASK_REVIEW_FORBIDDEN"

        returned = review_corrective_task(
            db,
            task,
            CorrectiveTaskReview(decision="return", note="报告编号与附件不一致"),
            qc,
        )
        assert returned.status == "in_progress"
        assert returned.reviewed_by == "qc"

        submit_corrective_task(
            db,
            task,
            CorrectiveTaskSubmit(result="已更正报告编号并重新上传附件"),
            data_steward,
        )
        closed = review_corrective_task(
            db,
            task,
            CorrectiveTaskReview(decision="approve", note="证据完整"),
            qc,
        )
        assert closed.status == "closed"
        assert closed.closed_by == "qc"
        assert closed.review_note == "证据完整"
