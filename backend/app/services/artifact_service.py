"""智能体产出文件的归属登记与下载鉴权。

为什么需要它：报告文件名可猜（inspection-report-日期-运行号.md），
只要知道文件名就能下载等于没有权限控制。这里把文件绑定到「哪次运行、谁发起」，
下载时按归属人/管理员校验。
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.agent import AgentArtifact
from app.models.system import User


def register(
    db: Session,
    path: Path,
    user: User,
    *,
    kind: str = "report",
    run_id: int | None = None,
) -> AgentArtifact:
    """登记文件归属。同一文件名重复登记时更新归属，不重复插入。"""
    row = db.scalar(select(AgentArtifact).where(AgentArtifact.filename == path.name))
    if row is None:
        row = AgentArtifact(
            filename=path.name,
            kind=kind,
            run_id=run_id,
            user_id=user.id,
            size_bytes=path.stat().st_size if path.is_file() else 0,
        )
        db.add(row)
    else:
        row.run_id = run_id or row.run_id
        row.user_id = user.id
        row.kind = kind
        row.size_bytes = path.stat().st_size if path.is_file() else row.size_bytes
    db.commit()
    return row


def authorize(db: Session, filename: str, user: User) -> AgentArtifact | None:
    """校验下载权限：本人或管理员。历史遗留的无归属文件只有管理员能取。"""
    row = db.scalar(select(AgentArtifact).where(AgentArtifact.filename == filename))
    if row is None:
        if user.role == "admin":
            return None
        raise AppError("FILE_FORBIDDEN", "该文件没有归属记录，仅管理员可下载", 403)
    if user.role != "admin" and row.user_id != user.id:
        raise AppError("FILE_FORBIDDEN", "该文件由其他账号生成，无权下载", 403)
    return row


__all__ = ["authorize", "register"]
