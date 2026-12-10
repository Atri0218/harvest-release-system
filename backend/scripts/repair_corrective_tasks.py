"""归一化历史处置任务，补齐责任人、期限并关闭重复快照。

仅处理 open/in_progress/submitted 任务；已处理任务保留原始审计记录。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
import sys

from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import SessionLocal
from app.models.business import CorrectiveTask, CropCycle, HarvestLot, Plot
from app.models.mixins import utcnow
from app.models.system import User
from app.services.lot_service import TASK_ROLE_BY_DISPOSITION


def repair() -> dict[str, int]:
    db = SessionLocal()
    stats = {"assigned": 0, "due_dates": 0, "duplicates_closed": 0}
    try:
        tasks = db.scalars(
            select(CorrectiveTask)
            .where(CorrectiveTask.status.in_(["open", "in_progress", "submitted"]))
            .order_by(CorrectiveTask.id)
        ).all()
        for task in tasks:
            base_id = db.scalar(
                select(Plot.base_id)
                .join(CropCycle, CropCycle.plot_id == Plot.id)
                .join(HarvestLot, HarvestLot.crop_cycle_id == CropCycle.id)
                .where(HarvestLot.id == task.lot_id)
            )
            if task.assignee_id is None:
                role = TASK_ROLE_BY_DISPOSITION.get(task.disposition_type, "operator")
                assignee = db.scalar(
                    select(User)
                    .where(
                        User.role == role,
                        User.status == 1,
                        User.base_id == base_id,
                    )
                    .order_by(User.id)
                    .limit(1)
                )
                if assignee is None:
                    assignee = db.scalar(
                        select(User)
                        .where(User.role == role, User.status == 1)
                        .order_by(User.id)
                        .limit(1)
                    )
                if assignee is not None:
                    task.assignee_id = assignee.id
                    stats["assigned"] += 1
            if task.due_date is None:
                task.due_date = date.today() + timedelta(days=2)
                stats["due_dates"] += 1

        groups: dict[tuple[int, str], list[CorrectiveTask]] = defaultdict(list)
        for task in tasks:
            if task.status in {"open", "in_progress"}:
                groups[(task.lot_id, task.issue_code)].append(task)
        for duplicates in groups.values():
            if len(duplicates) < 2:
                continue
            keep = max(duplicates, key=lambda task: task.id)
            for task in duplicates:
                if task.id == keep.id:
                    continue
                task.status = "closed"
                task.closed_by = "system"
                task.closed_at = utcnow()
                task.reviewed_by = "system"
                task.reviewed_at = task.closed_at
                task.review_note = f"同一问题的旧任务快照，已归并到任务 {keep.id}"
                task.evidence_json = {
                    **(task.evidence_json or {}),
                    "superseded_by_task_id": keep.id,
                }
                stats["duplicates_closed"] += 1
        db.commit()
        return stats
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    result = repair()
    for key, value in result.items():
        print(f"{key}={value}")
