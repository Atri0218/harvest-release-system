from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models.agent import AgentConfiguration, AgentRun, ModelService
from app.models.system import User
from app.schemas.agent import (
    AgentConfigOut,
    AgentConfigUpdate,
    AgentRunOut,
    AgentRunRequest,
    ModelServiceOut,
    ModelServiceUpsert,
    ModelServiceTestRequest,
    ModelServiceTestResponse,
)
from app.schemas.common import Page
from app.schemas.common import MessageResponse
from app.services.agent_service import execute_agent, get_agent_config
from app.services.model_service import key_configured, test_model_service


router = APIRouter(tags=["智能体平台"])


@router.get("/model-services", response_model=list[ModelServiceOut])
def get_model_services(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> list[ModelServiceOut]:
    # 模型服务属于系统配置，与前端「模型服务管理」页面（仅管理员可见）保持一致；
    # 其他角色的业务智能体走 agent-platform，不依赖这份清单
    rows = db.scalars(select(ModelService).order_by(ModelService.id)).all()
    return [
        ModelServiceOut(
            **ModelServiceOut.model_validate(row).model_dump(exclude={"key_configured"}),
            key_configured=key_configured(row),
        )
        for row in rows
    ]


@router.post("/model-services", response_model=ModelServiceOut)
def create_model_service(
    payload: ModelServiceUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> ModelServiceOut:
    if payload.is_default:
        db.query(ModelService).update({ModelService.is_default: 0}, synchronize_session=False)
    service = ModelService(
        provider=payload.provider,
        display_name=payload.display_name,
        model_name=payload.model_name,
        base_url=payload.base_url,
        api_key_env=payload.api_key_env,
        is_default=1 if payload.is_default else 0,
        enabled=1 if payload.enabled else 0,
    )
    db.add(service)
    db.commit()
    db.refresh(service)
    return ModelServiceOut(
        **ModelServiceOut.model_validate(service).model_dump(exclude={"key_configured"}),
        key_configured=key_configured(service),
    )


@router.put("/model-services/{service_id}", response_model=ModelServiceOut)
def update_model_service(
    service_id: int,
    payload: ModelServiceUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> ModelServiceOut:
    service = db.get(ModelService, service_id)
    if service is None:
        raise AppError("MODEL_SERVICE_NOT_FOUND", "模型服务不存在", 404)
    if payload.is_default:
        db.query(ModelService).filter(ModelService.id != service_id).update(
            {ModelService.is_default: 0},
            synchronize_session=False,
        )
    service.provider = payload.provider
    service.display_name = payload.display_name
    service.model_name = payload.model_name
    service.base_url = payload.base_url
    service.api_key_env = payload.api_key_env
    service.is_default = 1 if payload.is_default else 0
    service.enabled = 1 if payload.enabled else 0
    db.commit()
    db.refresh(service)
    return ModelServiceOut(
        **ModelServiceOut.model_validate(service).model_dump(exclude={"key_configured"}),
        key_configured=key_configured(service),
    )


@router.delete("/model-services/{service_id}", response_model=MessageResponse)
def disable_model_service(
    service_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> MessageResponse:
    service = db.get(ModelService, service_id)
    if service is None:
        raise AppError("MODEL_SERVICE_NOT_FOUND", "模型服务不存在", 404)
    service.enabled = 0
    service.is_default = 0
    db.commit()
    return MessageResponse(message="模型服务已停用")


@router.post("/model-services/{service_id}/test", response_model=ModelServiceTestResponse)
def post_model_test(
    service_id: int,
    payload: ModelServiceTestRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> ModelServiceTestResponse:
    service = db.get(ModelService, service_id)
    if service is None:
        raise AppError("MODEL_SERVICE_NOT_FOUND", "模型服务不存在", 404)
    return test_model_service(db, service, payload.prompt)


@router.get("/agent-config", response_model=AgentConfigOut)
def get_config(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> AgentConfigOut:
    return AgentConfigOut.model_validate(get_agent_config(db))


@router.put("/agent-config", response_model=AgentConfigOut)
def put_config(
    payload: AgentConfigUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> AgentConfigOut:
    config = get_agent_config(db)
    values = payload.model_dump()
    values["retrieval_enabled"] = 1 if payload.retrieval_enabled else 0
    values["enabled"] = 1 if payload.enabled else 0
    for key, value in values.items():
        setattr(config, key, value)
    db.commit()
    db.refresh(config)
    return AgentConfigOut.model_validate(config)


@router.get("/agent-configurations", response_model=list[AgentConfigOut])
def list_agent_configurations(
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> list[AgentConfigOut]:
    rows = db.scalars(
        select(AgentConfiguration)
        .where(AgentConfiguration.agent_key.in_(["harvest", "weather", "steward"]))
        .order_by(AgentConfiguration.id)
    ).all()
    return [AgentConfigOut.model_validate(row) for row in rows]


@router.put("/agent-configurations/{agent_key}", response_model=AgentConfigOut)
def put_agent_configuration(
    agent_key: str,
    payload: AgentConfigUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("admin")),
) -> AgentConfigOut:
    if agent_key not in {"harvest", "weather", "steward"}:
        raise AppError("AGENT_KEY_INVALID", "未知业务智能体", 404)
    config = db.scalar(
        select(AgentConfiguration).where(AgentConfiguration.agent_key == agent_key)
    )
    if config is None:
        raise AppError("AGENT_CONFIG_MISSING", "该智能体尚无编排配置", 404)
    values = payload.model_dump()
    values["retrieval_enabled"] = 1 if payload.retrieval_enabled else 0
    values["enabled"] = 1 if payload.enabled else 0
    for key, value in values.items():
        setattr(config, key, value)
    db.commit()
    db.refresh(config)
    return AgentConfigOut.model_validate(config)


@router.post("/assistant/runs", response_model=AgentRunOut)
def post_run(
    payload: AgentRunRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AgentRunOut:
    return execute_agent(db, user, payload.task)


@router.get("/assistant/runs", response_model=Page[AgentRunOut])
def get_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[AgentRunOut]:
    stmt = select(AgentRun).options(selectinload(AgentRun.steps))
    if user.role != "admin":
        stmt = stmt.where(AgentRun.user_id == user.id)
    rows = db.scalars(
        stmt.order_by(AgentRun.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    total_stmt = select(AgentRun.id)
    if user.role != "admin":
        total_stmt = total_stmt.where(AgentRun.user_id == user.id)
    total = len(db.scalars(total_stmt).all())
    return Page(
        items=[AgentRunOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/assistant/runs/{run_id}", response_model=AgentRunOut)
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AgentRunOut:
    row = db.scalar(
        select(AgentRun)
        .options(selectinload(AgentRun.steps))
        .where(AgentRun.id == run_id)
    )
    if row is None or (user.role != "admin" and row.user_id != user.id):
        raise AppError("AGENT_RUN_NOT_FOUND", "Agent 运行记录不存在", 404)
    return AgentRunOut.model_validate(row)
