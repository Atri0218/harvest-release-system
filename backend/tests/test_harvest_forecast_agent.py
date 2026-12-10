from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.agents import tools
from app.core.database import Base
from app.core.exceptions import AppError
from app.models.business import CropCycle, CropVarietyProfile, HarvestLot, Plot, Site
from app.models.system import User


def _seed(db: Session) -> tuple[CropCycle, User]:
    site = Site(base_code="F-01", base_name="预测基地", status=1)
    db.add(site)
    db.flush()
    plot = Plot(base_id=site.id, plot_code="F-A01", name="预测棚", status=1)
    db.add(plot)
    db.flush()
    profile = CropVarietyProfile(
        crop_code="CUCUMBER",
        crop_name="黄瓜",
        variety="测试品种",
        cultivation_type="greenhouse",
        maturity_basis="transplant",
        maturity_days_min=30,
        maturity_days_max=90,
        harvest_type="continuous",
        season="2026秋",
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
        crop_code="CUCUMBER",
        crop_name="黄瓜",
        variety="测试品种",
        season="2026秋",
        plant_date=date(2026, 10, 1),
        planned_harvest_date=date(2026, 11, 20),
    )
    user = User(
        username="operator",
        display_name="生产统计员",
        password_hash="unused",
        role="operator",
        base_id=site.id,
        status=1,
    )
    db.add_all([cycle, user])
    db.commit()
    return cycle, user


def test_forecast_preview_and_confirm_create_planned_lot_then_undo() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        cycle, operator = _seed(db)

        preview = tools.preview_create_harvest_lot_from_forecast(
            db,
            operator,
            {"cycle_id": cycle.id, "planned_harvest_date": "2026-11-20"},
        )
        assert preview["action_type"] == "create_harvest_lot_from_forecast"
        assert preview["preview"]["计划采收日"] == "2026-11-20"
        assert preview["preview"]["创建后状态"].startswith("planned")

        created = tools.create_harvest_lot_from_forecast(
            db,
            operator,
            {"cycle_id": cycle.id, "planned_harvest_date": "2026-11-20"},
        )
        lot = db.scalar(select(HarvestLot).where(HarvestLot.crop_cycle_id == cycle.id))
        assert lot is not None
        assert lot.status == "planned"
        assert lot.created_by == "operator"
        assert created["data"]["lot_no"] == lot.lot_no

        with pytest.raises(AppError) as exc:
            tools.create_harvest_lot_from_forecast(
                db,
                operator,
                {"cycle_id": cycle.id, "planned_harvest_date": "2026-11-21"},
            )
        assert exc.value.code == "HARVEST_LOT_EXISTS"

        undone = tools.undo({"kind": "delete_forecast_lot", "lot_id": lot.id}, db, operator)
        assert undone["data"]["lot_id"] == lot.id
        assert db.get(HarvestLot, lot.id) is None


def test_forecast_requires_maturity_data() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        cycle, operator = _seed(db)
        cycle.variety_profile_id = None
        db.commit()

        with pytest.raises(AppError) as exc:
            tools.preview_create_harvest_lot_from_forecast(
                db,
                operator,
                {"cycle_id": cycle.id},
            )
        assert exc.value.code == "HARVEST_FORECAST_INCOMPLETE"
