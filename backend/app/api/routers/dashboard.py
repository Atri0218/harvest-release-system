from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.agent import AgentRun
from app.models.business import CheckRun, CropCycle, HarvestLot, Plot
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.models.system import User
from app.schemas.business import DashboardSummary
from app.services.lot_service import list_lots


router = APIRouter(prefix="/dashboard", tags=["工作台"])


@router.get("/summary", response_model=DashboardSummary)
def get_summary(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> DashboardSummary:
    lot_stmt = (
        select(func.count(HarvestLot.id))
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
    )
    pending_stmt = lot_stmt.where(HarvestLot.status == "pending_release")
    if user.role != "admin":
        lot_stmt = lot_stmt.where(Plot.base_id == user.base_id)
        pending_stmt = pending_stmt.where(Plot.base_id == user.base_id)
    lots_total = int(db.scalar(lot_stmt) or 0)
    pending_release = int(db.scalar(pending_stmt) or 0)
    blocked_stmt = (
        select(func.count(HarvestLot.id))
        .join(CheckRun, CheckRun.id == HarvestLot.latest_check_run_id)
        .join(CropCycle, CropCycle.id == HarvestLot.crop_cycle_id)
        .join(Plot, Plot.id == CropCycle.plot_id)
        .where(
            CheckRun.gate_status == "blocked",
            HarvestLot.status.notin_(["released", "harvested", "closed", "cancelled"]),
        )
    )
    if user.role != "admin":
        blocked_stmt = blocked_stmt.where(Plot.base_id == user.base_id)
    blocked_runs = int(db.scalar(blocked_stmt) or 0)
    documents_total = int(db.scalar(select(func.count(KnowledgeDocument.id))) or 0)
    documents_ready = int(
        db.scalar(
            select(func.count(KnowledgeDocument.id)).where(KnowledgeDocument.status == "ready")
        )
        or 0
    )
    chunks_total = int(
        db.scalar(select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.is_current == 1)) or 0
    )
    agent_runs_total = int(
        db.scalar(
            select(func.count(AgentRun.id)).where(AgentRun.user_id == user.id)
            if user.role != "admin"
            else select(func.count(AgentRun.id))
        )
        or 0
    )
    recent_lots, _ = list_lots(
        db,
        user,
        page=1,
        page_size=5,
        status=None,
        base_id=None,
        start_date=None,
        end_date=None,
    )
    recent_docs = db.scalars(
        select(KnowledgeDocument).order_by(KnowledgeDocument.updated_at.desc()).limit(5)
    ).all()
    return DashboardSummary(
        lots_total=lots_total,
        pending_release=pending_release,
        blocked_runs=blocked_runs,
        documents_total=documents_total,
        documents_ready=documents_ready,
        chunks_total=chunks_total,
        agent_runs_total=agent_runs_total,
        recent_lots=recent_lots,
        recent_documents=[
            {
                "id": item.id,
                "title": item.title,
                "filename": item.filename,
                "status": item.status,
                "updated_at": item.updated_at,
            }
            for item in recent_docs
        ],
    )
