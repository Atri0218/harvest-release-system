from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.tools import preview_create_spray_event
from app.core.database import Base
from app.models.business import (
    CropCycle,
    PesticideRegistration,
    Plot,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User


def test_spray_preview_flags_dose_and_usage_limit() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(base_code="T01", base_name="测试基地", status=1)
        db.add(site)
        db.flush()
        plot = Plot(
            base_id=site.id,
            plot_code="D03",
            name="辣椒棚",
            status=1,
        )
        db.add(plot)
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
        registration = PesticideRegistration(
            registration_no="DEMO-INS-01",
            pesticide_name="演示杀虫剂A（吡虫啉复配）",
            label_version="demo-v1",
            effective_from=date(2026, 1, 1),
            approved_crops=["PEPPER"],
            phi_days_by_crop={"PEPPER": 7},
            max_times_per_season=1,
            max_dose_per_mu=Decimal("20.00"),
            dose_unit="ml/亩",
        )
        db.add(registration)
        db.flush()
        previous = SprayEvent(
            crop_cycle_id=cycle.id,
            spray_date=date(2026, 11, 1),
            raw_text="上一次施药",
            status="confirmed",
        )
        previous.items.append(
            SprayItem(
                reg_no_confirmed=registration.registration_no,
                reg_snapshot_id=registration.id,
                dose=Decimal("10.00"),
                dose_unit="ml/亩",
                status="confirmed",
            )
        )
        db.add(previous)
        user = User(
            username="operator",
            display_name="生产统计员",
            password_hash="unused",
            role="operator",
            base_id=site.id,
            status=1,
        )
        db.add(user)
        db.commit()

        preview = preview_create_spray_event(
            db,
            user,
            {
                "cycle_id": cycle.id,
                "spray_date": "2026-11-16",
                "raw_text": "D03 辣椒使用登记证 DEMO-INS-01，25ml/亩",
                "items": [
                    {
                        "reg_no": "DEMO-INS-01",
                        "dose": 25,
                        "dose_unit": "ml/亩",
                    }
                ],
            },
        )
        warnings = " ".join(preview["warnings"])
        assert "超过登记上限" in warnings
        assert "超过登记上限 1 次" in warnings
        assert preview["preview"]["药剂"][0]["phi_days"] == 7
        assert preview["preview"]["药剂"][0]["times_including_current"] == 2
