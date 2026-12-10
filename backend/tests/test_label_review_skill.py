from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents.tools import review_pesticide_label
from app.core.database import Base
from app.models.business import (
    CropCycle,
    HarvestLot,
    PesticideRegistration,
    Plot,
    Site,
    SprayEvent,
    SprayItem,
)
from app.models.system import User


def test_label_review_checks_crop_limits_and_existing_usage() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        site = Site(base_code="T01", base_name="标签测试基地", status=1)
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
            planned_harvest_date=date(2026, 11, 20),
        )
        db.add(cycle)
        db.flush()
        lot = HarvestLot(
            lot_no="H-LABEL-001",
            crop_cycle_id=cycle.id,
            planned_harvest_date=date(2026, 11, 20),
            status="planned",
        )
        db.add(lot)
        registration = PesticideRegistration(
            registration_no="PD-LABEL-001",
            pesticide_name="测试杀虫剂",
            label_version="v1",
            effective_from=date(2026, 1, 1),
            approved_crops=["PEPPER"],
            phi_days_by_crop={"PEPPER": 7},
            max_times_per_season=2,
            max_dose_per_mu=Decimal("20.00"),
            dose_unit="ml/亩",
            source="测试登记资料",
        )
        db.add(registration)
        db.flush()
        event = SprayEvent(
            crop_cycle_id=cycle.id,
            spray_date=date(2026, 11, 10),
            raw_text="测试用药",
            status="confirmed",
        )
        event.items.append(
            SprayItem(
                reg_no_confirmed=registration.registration_no,
                reg_snapshot_id=registration.id,
                dose=Decimal("20.00"),
                dose_unit="ml/亩",
                status="confirmed",
            )
        )
        db.add(event)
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

        result = review_pesticide_label(
            db,
            user,
            {
                "reg_no": "PD-LABEL-001",
                "crop_code": "PEPPER",
            },
        )
        data = result["data"]
        assert data["mode"] == "pesticide_label_review"
        assert data["conclusion"] == "applicable"
        assert data["registrations"][0]["target_crop_approved"] is True
        assert data["registrations"][0]["phi_days"] == 7
        assert data["usage_summary"][0]["active_lots"][0]["lot_no"] == "H-LABEL-001"

        rejected = review_pesticide_label(
            db,
            user,
            {
                "reg_no": "PD-LABEL-001",
                "crop_code": "TOMATO",
            },
        )
        assert rejected["data"]["conclusion"] == "not_applicable"
        assert any(
            issue["code"] == "CROP_NOT_APPROVED"
            for issue in rejected["data"]["issues"]
        )
