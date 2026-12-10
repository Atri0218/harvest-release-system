"""业务智能体平台接口：目录、运行、运行记录、待确认动作、报告下载。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.agents import catalog as agent_catalog
from app.agents.gateway import execute_pending, undo_pending
from app.agents.runtime import load_run, serialize_run
from app.api.deps import get_current_user, require_roles
from app.core.database import get_db
from app.core.exceptions import AppError
from app.models.agent import AgentArtifact, AgentPendingAction, AgentRun
from app.models.system import User
from app.schemas.common import Page
from app.services import artifact_service

router = APIRouter(prefix="/agent-platform", tags=["业务智能体"])

EXPORT_DIR = Path(__file__).resolve().parents[3] / "exports"


class RunRequest(BaseModel):
    agent_key: str = Field(description="harvest / weather / steward")
    task: str = Field(min_length=1, max_length=2000)


class PendingOut(BaseModel):
    token: str
    run_id: int | None
    tool_name: str
    action_type: str
    target_type: str
    target_id: str
    preview: dict
    status: str
    created_at: datetime
    expires_at: datetime | None


@router.get("/catalog")
def get_catalog() -> list[dict]:
    return agent_catalog.list_agents()


@router.get("/health")
def get_health() -> dict:
    return agent_catalog.platform_health()


@router.post("/run")
def run_agent(
    payload: RunRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator", "qc")),
) -> dict:
    result = agent_catalog.run_agent(db, user, payload.agent_key, payload.task)
    return _hydrate_pending(db, result)


@router.get("/runs")
def list_runs(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    agent_key: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Page[dict]:
    type_map = {
        "harvest": "harvest_forecast",
        "weather": "weather_risk",
        "steward": "router_skill",
    }
    stmt = select(AgentRun)
    count_stmt = select(func.count()).select_from(AgentRun)
    if user.role != "admin":
        stmt = stmt.where(AgentRun.user_id == user.id)
        count_stmt = count_stmt.where(AgentRun.user_id == user.id)
    if agent_key and agent_key in type_map:
        stmt = stmt.where(AgentRun.agent_type == type_map[agent_key])
        count_stmt = count_stmt.where(AgentRun.agent_type == type_map[agent_key])
    total = db.scalar(count_stmt) or 0
    rows = db.scalars(
        stmt.order_by(AgentRun.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    items = [
        {
            "id": r.id,
            "task": r.task,
            "agent_type": r.agent_type,
            "status": r.status,
            "finish_reason": r.finish_reason,
            "answer": (r.answer or "")[:400],
            "steps_count": r.steps_count,
            "trace_url": r.trace_url,
            "total_tokens": r.total_tokens,
            "started_at": r.started_at.isoformat() if r.started_at else None,
        }
        for r in rows
    ]
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get("/runs/{run_id}")
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    run = load_run(db, run_id, user)
    payload = serialize_run(db, run)
    actions = db.scalars(
        select(AgentPendingAction)
        .where(AgentPendingAction.run_id == run.id)
        .order_by(AgentPendingAction.id.desc())
    ).all()
    payload["pending_actions"] = [_pending_out(a).model_dump() for a in actions]
    artifact = db.scalar(
        select(AgentArtifact)
        .where(AgentArtifact.run_id == run.id)
        .order_by(AgentArtifact.id.desc())
    )
    if artifact is not None:
        payload["report_file"] = artifact.filename
        payload["download_path"] = f"/api/v1/agent-platform/downloads/{artifact.filename}"
    return payload


@router.get("/pending")
def list_pending(
    status: str = Query("pending"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[PendingOut]:
    stmt = select(AgentPendingAction).where(AgentPendingAction.status == status)
    if user.role != "admin":
        stmt = stmt.where(AgentPendingAction.user_id == user.id)
    rows = db.scalars(stmt.order_by(AgentPendingAction.id.desc()).limit(50)).all()
    return [_pending_out(a) for a in rows]


@router.post("/pending/{token}/confirm")
def confirm_pending(
    token: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator", "qc")),
) -> dict:
    action = _get_action(db, token, user)
    if action.status != "pending":
        raise AppError("PENDING_CONFLICT", f"该操作当前状态为 {action.status}，不能确认", 409)
    if action.expires_at and action.expires_at < datetime.utcnow():
        action.status = "expired"
        db.commit()
        raise AppError("PENDING_EXPIRED", "该操作已过期，请重新发起", 409)
    # 原子抢占：UPDATE ... WHERE status='pending' 只有一次能改到行（MySQL 下就是行锁），
    # 双击 / 并发请求里只有一个拿到执行权，其余 rowcount=0 直接 409，
    # 不会出现两条施药记录或两份处置任务。先查状态再执行的做法挡不住这个竞态。
    claimed = _claim(db, action.id, expected="pending", new_status="executing", executed_by=user.username)
    db.commit()
    if not claimed:
        db.refresh(action)
        raise AppError("PENDING_CONFLICT", f"该操作当前状态为 {action.status}，不能确认", 409)
    db.refresh(action)
    try:
        result = execute_pending(db, user, action)
    except Exception as exc:
        # 执行失败不能让状态停在 executing，也不能退回 pending（可能已部分写库）
        db.rollback()
        db.refresh(action)
        action.status = "failed"
        action.reason = f"{type(exc).__name__}: {str(exc)[:200]}"
        db.commit()
        raise
    return {
        "message": result.get("summary"),
        "token": token,
        "status": action.status,
        "undo_available": bool(action.undo_json),
    }


@router.post("/pending/{token}/undo")
def undo_action(
    token: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator", "qc")),
) -> dict:
    action = _get_action(db, token, user)
    if action.status != "executed":
        raise AppError("PENDING_CONFLICT", "只有已执行的操作才能撤销", 409)
    claimed = _claim(
        db,
        action.id,
        expected="executed",
        new_status="undoing",
        require_not_undone=True,
    )
    db.commit()
    if not claimed:
        db.refresh(action)
        raise AppError("PENDING_CONFLICT", "该操作已撤销或正在撤销", 409)
    db.refresh(action)
    try:
        result = undo_pending(db, user, action)
    except Exception as exc:
        db.rollback()
        db.refresh(action)
        action.status = "executed"
        db.commit()
        raise
    return {"message": result.get("summary"), "token": token, "status": action.status}


@router.get("/downloads/{filename}")
def download(
    filename: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FileResponse:
    safe = Path(filename).name
    path = EXPORT_DIR / safe
    if not path.is_file():
        raise AppError("FILE_NOT_FOUND", "文件不存在", 404)
    # 对象级权限：文件由谁生成，只有本人或管理员能下，不能靠"文件名猜不到"
    artifact_service.authorize(db, safe, user)
    return FileResponse(path, filename=safe)


def _hydrate_pending(db: Session, payload: dict) -> dict:
    """运行接口原本只回 token + preview，前端拿不到 status 就渲染不出「确认」按钮。
    这里按 token 补齐完整待确认记录，保证「运行完就能直接确认」。"""
    tokens = [p.get("token") for p in payload.get("pending_actions") or [] if p.get("token")]
    if not tokens:
        return payload
    rows = db.scalars(
        select(AgentPendingAction).where(AgentPendingAction.token.in_(tokens))
    ).all()
    payload["pending_actions"] = [_pending_out(a).model_dump() for a in rows]
    return payload


def _claim(
    db: Session,
    action_id: int,
    *,
    expected: str,
    new_status: str,
    executed_by: str | None = None,
    require_not_undone: bool = False,
) -> bool:
    """带前置状态的原子更新：只有把预期的旧状态改成新状态，才算抢到执行权。

    双击、前端重试、并发请求都只有一次 rowcount=1；
    其余请求拿不到锁也就不执行写库逻辑，从源头避免重复记账。
    """
    stmt = (
        update(AgentPendingAction)
        .where(
            AgentPendingAction.id == action_id,
            AgentPendingAction.status == expected,
        )
        .values(status=new_status)
    )
    if executed_by:
        stmt = stmt.values(executed_by=executed_by)
    if require_not_undone:
        stmt = stmt.where(AgentPendingAction.undone_at.is_(None))
    return bool(db.execute(stmt).rowcount)


def _get_action(db: Session, token: str, user: User) -> AgentPendingAction:
    action = db.scalar(select(AgentPendingAction).where(AgentPendingAction.token == token))
    if action is None or (user.role != "admin" and action.user_id != user.id):
        raise AppError("PENDING_NOT_FOUND", "待确认操作不存在", 404)
    return action


def _pending_out(action: AgentPendingAction) -> PendingOut:
    return PendingOut(
        token=action.token,
        run_id=action.run_id,
        tool_name=action.tool_name,
        action_type=action.action_type,
        target_type=action.target_type,
        target_id=action.target_id,
        preview=action.preview_json or {},
        status=action.status,
        created_at=action.created_at,
        expires_at=action.expires_at,
    )
