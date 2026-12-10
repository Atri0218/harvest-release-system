from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, create_engine, select
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.business import (
    CropCycle,
    CropVarietyProfile,
    PesticideRegistration,
    Plot,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User
from app.services.harvest_window_service import build_harvest_window


@compiles(TINYINT, "sqlite")
def _tinyint(_: TINYINT, __: object, **___: object) -> str:
    return "INTEGER"


@compiles(BigInteger, "sqlite")
def _bigint(_: BigInteger, __: object, **___: object) -> str:
    return "INTEGER"


def _engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def _registration(db: Session, phi_days: int = 7) -> PesticideRegistration:
    registration = PesticideRegistration(
        registration_no="PD2026-TEST-01",
        pesticide_name="测试杀虫剂",
        label_version="2026A",
        effective_from=date(2026, 1, 1),
        approved_crops=["TOMATO"],
        phi_days_by_crop={"TOMATO": phi_days},
        max_times_per_season=3,
    )
    db.add(registration)
    db.flush()
    return registration


def _cycle(db: Session, plot: Plot, *, planned: date | None, code: str = "TOMATO") -> CropCycle:
    profile = db.scalar(
        select(CropVarietyProfile).where(
            CropVarietyProfile.crop_code == code,
            CropVarietyProfile.source_version == "test-v1",
        )
    )
    if profile is None:
        profile = CropVarietyProfile(
            crop_code=code,
            crop_name="番茄",
            variety="测试品种",
            cultivation_type="greenhouse",
            maturity_basis="transplant",
            maturity_days_min=30,
            maturity_days_max=45,
            harvest_type="single",
            season="秋冬",
            region="安徽省太和县",
            source_doc="测试品种资料",
            source_version="test-v1",
            status=1,
        )
        db.add(profile)
        db.flush()
    cycle = CropCycle(
        plot_id=plot.id,
        variety_profile_id=profile.id,
        crop_code=code,
        crop_name="番茄",
        season="秋冬",
        plant_date=date(2026, 9, 1),
        planned_harvest_date=planned,
    )
    db.add(cycle)
    db.flush()
    return cycle


def _spray(
    db: Session,
    cycle: CropCycle,
    spray_date: date,
    registration: PesticideRegistration | None,
    *,
    confirmed: bool = True,
) -> SprayEvent:
    event = SprayEvent(
        crop_cycle_id=cycle.id,
        spray_date=spray_date,
        raw_text="测试施药",
        status="confirmed",
    )
    db.add(event)
    db.flush()
    db.add(
        SprayItem(
            spray_event_id=event.id,
            reg_no_confirmed=registration.registration_no if confirmed and registration else None,
            reg_snapshot_id=registration.id if confirmed and registration else None,
            dose=Decimal("30.00"),
            dose_unit="毫升/亩",
            status="confirmed",
        )
    )
    db.flush()
    return event


def _base(db: Session) -> tuple[Site, Plot, User]:
    site = Site(base_code="W-01", base_name="排产测试基地", status=1)
    db.add(site)
    db.flush()
    user = User(
        username="admin",
        display_name="管理员",
        password_hash="unused",
        role="admin",
        base_id=site.id,
        status=1,
    )
    db.add(user)
    plot = Plot(base_id=site.id, plot_code="W-A01", name="一号棚", status=1)
    db.add(plot)
    db.flush()
    return site, plot, user


def test_harvest_window_classifies_plots() -> None:
    engine = _engine()
    with Session(engine) as db:
        _site, plot, user = _base(db)
        registration = _registration(db, phi_days=7)

        # 11-01 施药 + 7 天 = 11-08，今天 11-10：已经可以采
        ready_cycle = _cycle(db, plot, planned=date(2026, 11, 9), code="TOMATO")
        _spray(db, ready_cycle, date(2026, 11, 1), registration)

        # 11-08 施药 + 7 天 = 11-15，计划 11-12 采收：计划早于可采日，属于计划冲突
        conflict_cycle = _cycle(db, plot, planned=date(2026, 11, 12), code="TOMATO")
        _spray(db, conflict_cycle, date(2026, 11, 8), registration)

        # 11-08 施药但没有计划日：还要等 5 天
        waiting_cycle = _cycle(db, plot, planned=None, code="TOMATO")
        _spray(db, waiting_cycle, date(2026, 11, 8), registration)

        # 没有施药记录：成熟窗口已过，仍属于可采收
        idle_cycle = _cycle(db, plot, planned=date(2026, 11, 20), code="TOMATO")

        # 施药明细未确认登记证版本：结论不可靠，只能给「证据不足」
        unknown_cycle = _cycle(db, plot, planned=date(2026, 11, 13), code="TOMATO")
        _spray(db, unknown_cycle, date(2026, 11, 9), registration, confirmed=False)

        result = build_harvest_window(db, user, today=date(2026, 11, 10))
        by_cycle = {item.cycle_id: item for item in result.items}

        ready = by_cycle[ready_cycle.id]
        assert ready.status == "ready"
        assert ready.earliest_harvest_date == date(2026, 11, 8)
        assert ready.remaining_days == -2
        assert ready.phi_days == 7
        assert ready.latest_spray_date == date(2026, 11, 1)

        conflict = by_cycle[conflict_cycle.id]
        assert conflict.status == "conflict"
        assert conflict.earliest_harvest_date == date(2026, 11, 15)
        assert "早于最早可采日" in conflict.note

        waiting = by_cycle[waiting_cycle.id]
        assert waiting.status == "waiting"
        assert waiting.remaining_days == 5

        idle = by_cycle[idle_cycle.id]
        assert idle.status == "ready"
        assert idle.earliest_harvest_date == date(2026, 10, 1)
        assert idle.maturity_end_date == date(2026, 10, 16)
        assert "预测成熟窗口" in idle.note

        unknown = by_cycle[unknown_cycle.id]
        assert unknown.status == "unknown"
        assert unknown.unconfirmed_items == 1

        # 可采的排最前，其次是计划冲突，再次等待，最后证据不足
        assert [item.status for item in result.items] == [
            "ready",
            "ready",
            "conflict",
            "waiting",
            "unknown",
        ]
        assert result.summary.ready == 2
        assert result.summary.conflict == 1
        assert result.summary.waiting == 1
        assert result.summary.unknown == 1


def test_harvest_window_horizon_filters_far_future() -> None:
    engine = _engine()
    with Session(engine) as db:
        _site, plot, user = _base(db)
        registration = _registration(db, phi_days=30)
        cycle = _cycle(db, plot, planned=None, code="TOMATO")
        # 11-01 + 30 天 = 12-01，距今天 11-10 还有 21 天
        _spray(db, cycle, date(2026, 11, 1), registration)

        narrow = build_harvest_window(db, user, today=date(2026, 11, 10), horizon_days=7)
        assert narrow.items == []
        assert narrow.summary.waiting == 0

        wide = build_harvest_window(db, user, today=date(2026, 11, 10), horizon_days=30)
        assert len(wide.items) == 1
        assert wide.items[0].remaining_days == 21


def test_harvest_window_ignores_missing_phi() -> None:
    engine = _engine()
    with Session(engine) as db:
        _site, plot, user = _base(db)
        # 登记证没登记本作物的间隔期，不能当 0 天处理
        registration = PesticideRegistration(
            registration_no="PD2026-TEST-02",
            pesticide_name="无间隔期登记证",
            label_version="2026A",
            effective_from=date(2026, 1, 1),
            approved_crops=["TOMATO"],
            phi_days_by_crop={},
        )
        db.add(registration)
        db.flush()
        cycle = _cycle(db, plot, planned=date(2026, 11, 12), code="TOMATO")
        _spray(db, cycle, date(2026, 11, 8), registration)

        result = build_harvest_window(db, user, today=date(2026, 11, 10))
        item = result.items[0]
        assert item.status == "unknown"
        assert item.missing_phi_items == 1
        assert item.earliest_harvest_date is None


def test_harvest_window_requires_maturity_cycle() -> None:
    engine = _engine()
    with Session(engine) as db:
        _site, plot, user = _base(db)
        cycle = CropCycle(
            plot_id=plot.id,
            crop_code="TOMATO",
            crop_name="番茄",
            season="秋冬",
            plant_date=date(2026, 9, 1),
            planned_harvest_date=date(2026, 11, 20),
        )
        db.add(cycle)
        db.commit()

        result = build_harvest_window(db, user, today=date(2026, 11, 10))
        item = result.items[0]
        assert item.status == "unknown"
        assert "未关联有效的品种成熟周期档案" in item.note
        assert item.earliest_harvest_date is None
