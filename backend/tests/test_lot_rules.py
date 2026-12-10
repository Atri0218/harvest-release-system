from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, create_engine, func, select
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.business import (
    CorrectiveTask,
    CropCycle,
    HarvestLot,
    PesticideRegistration,
    Plot,
    ResidueTest,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.services.lot_service import evaluate_lot
from app.services.lot_service import run_check


@compiles(TINYINT, "sqlite")
def _compile_tinyint_for_sqlite(_: TINYINT, __: object, **___: object) -> str:
    return "INTEGER"


@compiles(BigInteger, "sqlite")
def _compile_bigint_for_sqlite(_: BigInteger, __: object, **___: object) -> str:
    return "INTEGER"


def _seed_lot(db: Session, planned_date: date = date(2026, 11, 8)) -> HarvestLot:
    site = Site(id=1, base_code="T-01", base_name="测试基地", status=1)
    db.add(site)
    db.flush()
    plot = Plot(
        id=1,
        base_id=site.id,
        plot_code="T-A01",
        name="测试棚",
        area_mu=Decimal("1.00"),
        status=1,
    )
    db.add(plot)
    db.flush()
    cycle = CropCycle(
        id=1,
        plot_id=plot.id,
        crop_code="CUCUMBER",
        crop_name="黄瓜",
        season="测试茬口",
        planned_harvest_date=planned_date,
    )
    db.add(cycle)
    db.flush()
    registration = PesticideRegistration(
        id=1,
        registration_no="PD-TEST-001",
        pesticide_name="测试农药",
        label_version="V1",
        effective_from=date(2026, 1, 1),
        approved_crops=["CUCUMBER"],
        phi_days_by_crop={"CUCUMBER": 7},
        max_times_per_season=2,
        max_dose_per_mu=Decimal("30.00"),
        dose_unit="ml/亩",
    )
    db.add(registration)
    db.flush()
    event = SprayEvent(
        id=1,
        crop_cycle_id=cycle.id,
        spray_date=date(2026, 11, 1),
        raw_text="测试施药",
        status="confirmed",
    )
    event.items.append(
        SprayItem(
            id=1,
            reg_no_confirmed=registration.registration_no,
            reg_snapshot_id=registration.id,
            dose=Decimal("20.00"),
            dose_unit="ml/亩",
            status="confirmed",
        )
    )
    db.add(event)
    lot = HarvestLot(
        id=1,
        lot_no="H-TEST-001",
        crop_cycle_id=cycle.id,
        planned_harvest_date=planned_date,
        status="planned",
    )
    db.add(lot)
    db.commit()
    db.refresh(lot)
    return lot


def test_check_requires_residue_test_then_allows_safe_date() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        lot = _seed_lot(db)
        status, issues, evidence, first_hash = evaluate_lot(db, lot)
        assert status == "needs_review"
        assert any(issue["code"] == "RESIDUE_TEST_MISSING" for issue in issues)
        assert evidence["earliest_allowed_date"] == "2026-11-08"

        db.add(
            ResidueTest(
                id=1,
                lot_id=lot.id,
                tested_at=date(2026, 11, 7),
                item="测试残留",
                result=Decimal("0.01"),
                limit_value=Decimal("0.50"),
                unit="mg/kg",
                passed=1,
            )
        )
        db.commit()
        status, issues, _, second_hash = evaluate_lot(db, lot)
        assert status == "allowed"
        assert issues == []
        assert first_hash != second_hash


def test_short_phi_blocks_by_planned_date() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        lot = _seed_lot(db, planned_date=date(2026, 11, 6))
        status, issues, _, _ = evaluate_lot(db, lot)
        assert status == "blocked"
        assert any(issue["code"] == "PHI_NOT_SATISFIED" for issue in issues)


def test_blocked_check_generates_corrective_task() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        lot = _seed_lot(db, planned_date=date(2026, 11, 6))
        user = User(
            id=1,
            username="admin",
            display_name="管理员",
            password_hash="unused",
            role="admin",
            status=1,
        )
        db.add(user)
        db.commit()
        run_check(db, lot, user)
        tasks = db.query(CorrectiveTask).all()
        assert any(task.issue_code == "PHI_NOT_SATISFIED" for task in tasks)
        assert any(task.issue_code == "RESIDUE_TEST_MISSING" for task in tasks)


def test_same_issue_is_reused_instead_of_creating_duplicate_task() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        lot = _seed_lot(db, planned_date=date(2026, 11, 6))
        user = User(
            id=1,
            username="admin",
            display_name="管理员",
            password_hash="unused",
            role="admin",
            status=1,
        )
        db.add(user)
        db.commit()
        run_check(db, lot, user)

        lot.planned_harvest_date = date(2026, 11, 7)
        db.commit()
        second = run_check(db, db.get(HarvestLot, lot.id), user)

        count = db.scalar(
            select(func.count())
            .select_from(CorrectiveTask)
            .where(
                CorrectiveTask.lot_id == lot.id,
                CorrectiveTask.issue_code == "PHI_NOT_SATISFIED",
            )
        )
        task = db.scalar(
            select(CorrectiveTask).where(
                CorrectiveTask.lot_id == lot.id,
                CorrectiveTask.issue_code == "PHI_NOT_SATISFIED",
            )
        )
        assert count == 1
        assert task is not None
        assert task.check_run_id == second.id


def test_release_rejects_future_harvest_date() -> None:
    """实际采收日不能晚于今天：货还没采就放行，安全间隔期判定会用未来日糊弄过去。"""
    from datetime import timedelta

    import pytest

    from app.core.exceptions import AppError
    from app.schemas.business import LotDecisionRequest
    from app.services.lot_service import decision_lot

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        lot = _seed_lot(db)
        db.add(
            ResidueTest(
                id=2,
                lot_id=lot.id,
                tested_at=date(2026, 11, 7),
                item="测试残留",
                result=Decimal("0.01"),
                limit_value=Decimal("0.50"),
                unit="mg/kg",
                passed=1,
            )
        )
        user = User(
            id=2,
            username="qc",
            display_name="质量员",
            password_hash="unused",
            role="qc",
            status=1,
        )
        db.add(user)
        db.commit()
        run_check(db, lot, user)
        assert lot.status == "pending_release"

        payload = LotDecisionRequest(
            action="release",
            signature="质量负责人签字",
            actual_harvest_date=date.today() + timedelta(days=1),
        )
        with pytest.raises(AppError) as exc:
            decision_lot(db, lot, payload, user)
        assert exc.value.code == "ACTUAL_HARVEST_DATE_INVALID"
