from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.core.settings import settings
from app.models.agent import AgentConfiguration, ModelService
from app.models.business import CropCycle, PesticideRegistration, Plot, Site, SprayEvent, SprayItem
from app.models.knowledge import KnowledgeEvalCase
from app.models.system import User
from app.seed_demo import seed_demo
from app.services.evaluation_service import DEFAULT_EVAL_CASES


def seed() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        admin = db.scalar(select(User).where(User.username == settings.seed_admin_username))
        if admin is None:
            db.add(
                User(
                    username=settings.seed_admin_username,
                    display_name="系统管理员",
                    password_hash=hash_password(settings.seed_admin_password),
                    role="admin",
                    base_id=None,
                    status=1,
                )
            )
        qwen = db.scalar(
            select(ModelService).where(ModelService.provider == "dashscope")
        )
        if qwen is None:
            qwen = ModelService(
                provider="dashscope",
                display_name="通义千问",
                model_name=settings.chat_model,
                base_url=settings.chat_base_url,
                api_key_env=settings.chat_api_key_env,
                is_default=1,
                enabled=1,
            )
            db.add(qwen)
            db.flush()
        config = db.scalar(
            select(AgentConfiguration).where(AgentConfiguration.is_default == 1)
        )
        if config is None:
            db.add(
                AgentConfiguration(
                    name="采收放行复核助手",
                    system_prompt=(
                        "你是基地采收放行系统助手。使用中文、准确、简洁地组织证据。"
                        "业务事实以数据库查询结果为准，制度说明必须来自知识库真实片段。"
                        "不得替代 QC 放行或签发合格证。"
                    ),
                    model_service_id=qwen.id,
                    temperature=0.2,
                    retrieval_enabled=1,
                    max_steps=settings.agent_max_steps,
                    timeout_seconds=settings.agent_max_seconds,
                    enabled_tools=[
                        "lookup_lot",
                        "search_knowledge",
                        "calculate_earliest_allowed",
                        "get_registration",
                        "get_check_run",
                    ],
                    is_default=1,
                )
            )
        if not db.scalar(select(KnowledgeEvalCase.id).limit(1)):
            for item in DEFAULT_EVAL_CASES:
                db.add(
                    KnowledgeEvalCase(
                        **item,
                        enabled=1,
                        created_by=settings.seed_admin_username,
                    )
                )
        if settings.seed_demo_data:
            site = db.scalar(select(Site).where(Site.base_code == "DEMO-01"))
            if site is None:
                site = Site(base_code="DEMO-01", base_name="示范基地", status=1)
                db.add(site)
                db.flush()
                plot = Plot(
                    base_id=site.id,
                    plot_code="A3-03",
                    name="A3-03 棚",
                    area_mu=Decimal("2.50"),
                    status=1,
                )
                db.add(plot)
                db.flush()
                cycle = CropCycle(
                    plot_id=plot.id,
                    crop_code="CUCUMBER",
                    crop_name="黄瓜",
                    crop_category="蔬菜",
                    variety="津优",
                    season="2026 冬春",
                    plant_date=date(2026, 9, 20),
                    planned_harvest_date=date(2026, 11, 8),
                )
                db.add(cycle)
                registration = PesticideRegistration(
                    registration_no="PD20090123",
                    pesticide_name="吡虫啉",
                    label_version="2026-01",
                    effective_from=date(2026, 1, 1),
                    approved_crops=["CUCUMBER", "TOMATO"],
                    phi_days_by_crop={"CUCUMBER": 7, "TOMATO": 7},
                    max_times_per_season=2,
                    max_dose_per_mu=Decimal("30.00"),
                    dose_unit="ml/亩",
                    clause_text="黄瓜、番茄安全间隔期 7 天，每季最多使用 2 次。",
                    source="演示登记资料",
                )
                db.add(registration)
                db.flush()
                event = SprayEvent(
                    crop_cycle_id=cycle.id,
                    spray_date=date(2026, 11, 1),
                    raw_text="11 月 1 日上午，A3-03 打吡虫啉",
                    operator="operator",
                    confirmed_by="operator",
                    status="confirmed",
                )
                event.items.append(
                    SprayItem(
                        reg_no_confirmed=registration.registration_no,
                        reg_snapshot_id=registration.id,
                        dose=Decimal("25.00"),
                        dose_unit="ml/亩",
                        status="confirmed",
                        confirmed_by="operator",
                    )
                )
                db.add(event)
            demo_users = [
                ("qc", "质量放行员", "qc"),
                ("operator", "生产统计员", "operator"),
                ("data_steward", "数据管理员", "data_steward"),
            ]
            for username, display_name, role in demo_users:
                if db.scalar(select(User).where(User.username == username)) is None:
                    db.add(
                        User(
                            username=username,
                            display_name=display_name,
                            password_hash=hash_password(settings.seed_demo_password),
                            role=role,
                            base_id=site.id,
                            status=1,
                        )
                    )
            seed_demo(db)
        db.commit()
        print("Seed completed.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
