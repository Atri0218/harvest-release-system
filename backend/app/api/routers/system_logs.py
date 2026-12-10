"""日志查询：只读、只给管理员、只认白名单文件名。

安全边界：
- 文件名走白名单映射，不接受任何用户拼出的路径，杜绝 ../../etc/passwd
- 只读文件尾部，不在内存里加载整个文件
- 行数、导出行数都有上限，防止一次请求把几十万行塞进响应
"""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.database import get_db
from app.core.logging import get_log_dir
from app.models.mixins import utcnow
from app.models.system import OperationLog, User
from app.schemas.common import Page
from app.schemas.system_logs import (
    ActionBucket,
    DailyBucket,
    OperationLogRecord,
    OperationLogStats,
    SlowBucket,
    UserBucket,
)

router = APIRouter(prefix="/system", tags=["系统运维"])

LOG_FILES: dict[str, str] = {"app": "app.log", "error": "error.log"}
_MAX_LINES = 1000
_MAX_EXPORT_ROWS = 50000

# 单独取出来，测试里可以 dependency_overrides 掉，不必真造一个 admin 会话
admin_only = require_roles("admin")


def _tail_lines(path: Path, limit: int) -> tuple[list[str], bool]:
    if not path.exists():
        return [], False
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        remaining = handle.tell()
        block = 8192
        data = b""
        while remaining > 0 and data.count(b"\n") <= limit:
            step = min(block, remaining)
            remaining -= step
            handle.seek(remaining)
            data = handle.read(step) + data
    lines = data.decode("utf-8", "replace").splitlines()
    truncated = len(lines) > limit
    return lines[-limit:], truncated


def _file_info(key: str, filename: str) -> dict[str, object]:
    path = get_log_dir() / filename
    if not path.exists():
        return {"key": key, "name": filename, "exists": False, "size": 0, "updated_at": None}
    stat = path.stat()
    return {
        "key": key,
        "name": filename,
        "exists": True,
        "size": stat.st_size,
        "updated_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
    }


@router.get("/logs")
def list_log_files(_: User = Depends(admin_only)) -> dict[str, object]:
    return {
        "files": [_file_info(key, name) for key, name in LOG_FILES.items()],
        "log_dir": str(get_log_dir()),
    }


@router.get("/logs/tail")
def tail_log(
    file: str = Query(default="error", description="日志文件：app / error"),
    lines: int = Query(default=200, ge=1, le=_MAX_LINES),
    keyword: str | None = Query(default=None, max_length=80),
    _: User = Depends(admin_only),
) -> dict[str, object]:
    filename = LOG_FILES.get(file)
    if filename is None:
        # 未命中白名单统一按 app 处理，不暴露"哪些文件存在"这种信息
        file, filename = "app", LOG_FILES["app"]

    path = get_log_dir() / filename
    # 多取几倍再过滤，避免关键字命中率低时返回空
    raw_lines, truncated = _tail_lines(path, min(lines * 5, _MAX_LINES * 5))
    matched = raw_lines
    if keyword:
        needle = keyword.lower()
        matched = [line for line in raw_lines if needle in line.lower()]
    return {
        "file": file,
        "lines": matched[-lines:],
        "matched": len(matched),
        "truncated": truncated,
        "files": [_file_info(key, name) for key, name in LOG_FILES.items()],
    }


def _parse_dt(value: str | None) -> datetime | None:
    """接受带时区的 ISO 串，统一换算成库里的 UTC naive 时间。"""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _filters(
    start: datetime | None,
    end: datetime | None,
    user_id: int | None,
    action: str | None,
    result: str | None,
    keyword: str | None,
) -> list:
    conditions = []
    if start is not None:
        conditions.append(OperationLog.created_at >= start)
    if end is not None:
        conditions.append(OperationLog.created_at <= end)
    if user_id is not None:
        conditions.append(OperationLog.user_id == user_id)
    if action:
        conditions.append(OperationLog.action == action)
    if result:
        conditions.append(OperationLog.result == result)
    if keyword:
        pattern = f"%{keyword}%"
        conditions.append(
            or_(
                OperationLog.path.like(pattern),
                OperationLog.username.like(pattern),
                OperationLog.request_id.like(pattern),
                OperationLog.query.like(pattern),
            )
        )
    return conditions


@router.get("/operation-logs", response_model=Page[OperationLogRecord])
def list_operation_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    start: str | None = None,
    end: str | None = None,
    user_id: int | None = None,
    action: str | None = None,
    result: str | None = None,
    keyword: str | None = Query(default=None, max_length=80),
    db: Session = Depends(get_db),
    _: User = Depends(admin_only),
) -> Page[OperationLogRecord]:
    conditions = _filters(
        _parse_dt(start), _parse_dt(end), user_id, action, result, keyword
    )
    stmt = select(OperationLog)
    count_stmt = select(func.count(OperationLog.id))
    for condition in conditions:
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)

    rows = db.scalars(
        stmt.order_by(OperationLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[OperationLogRecord.model_validate(row) for row in rows],
        total=int(db.scalar(count_stmt) or 0),
        page=page,
        page_size=page_size,
    )


@router.get("/operation-logs/stats", response_model=OperationLogStats)
def operation_log_stats(
    days: int = Query(default=7, ge=1, le=90),
    db: Session = Depends(get_db),
    _: User = Depends(admin_only),
) -> OperationLogStats:
    since = utcnow() - timedelta(days=days)
    window = OperationLog.created_at >= since
    failed_flag = case((OperationLog.status_code >= 400, 1), else_=0)

    day_rows = db.execute(
        select(
            func.date(OperationLog.created_at),
            func.count(OperationLog.id),
            func.sum(failed_flag),
        )
        .where(window)
        .group_by(func.date(OperationLog.created_at))
        .order_by(func.date(OperationLog.created_at))
    ).all()

    action_rows = db.execute(
        select(OperationLog.action, func.count(OperationLog.id).label("total"))
        .where(window)
        .group_by(OperationLog.action)
        .order_by(func.count(OperationLog.id).desc())
        .limit(8)
    ).all()

    slow_rows = db.execute(
        select(
            OperationLog.action,
            OperationLog.path,
            func.count(OperationLog.id),
            func.avg(OperationLog.duration_ms),
        )
        .where(window, OperationLog.duration_ms >= 500)
        .group_by(OperationLog.action, OperationLog.path)
        .order_by(func.avg(OperationLog.duration_ms).desc())
        .limit(8)
    ).all()

    user_rows = db.execute(
        select(OperationLog.username, func.count(OperationLog.id).label("total"))
        .where(window, OperationLog.username.is_not(None))
        .group_by(OperationLog.username)
        .order_by(func.count(OperationLog.id).desc())
        .limit(8)
    ).all()

    totals = db.execute(
        select(
            func.count(OperationLog.id),
            func.sum(failed_flag),
            func.avg(OperationLog.duration_ms),
        ).where(window)
    ).one()

    return OperationLogStats(
        days=[
            DailyBucket(day=row[0], total=int(row[1]), failed=int(row[2] or 0))
            for row in day_rows
        ],
        top_actions=[ActionBucket(action=row[0], total=int(row[1])) for row in action_rows],
        top_slow=[
            SlowBucket(
                action=row[0], path=row[1], total=int(row[2]), avg_ms=round(float(row[3] or 0), 1)
            )
            for row in slow_rows
        ],
        top_users=[UserBucket(username=row[0], total=int(row[1])) for row in user_rows],
        total=int(totals[0] or 0),
        failed=int(totals[1] or 0),
        avg_ms=round(float(totals[2] or 0), 1),
    )


def _csv_stream(rows: list[OperationLog]) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    # BOM 让 Excel 正确识别 UTF-8 中文
    buffer.write("\ufeff")
    writer.writerow(
        [
            "时间(UTC)",
            "用户",
            "角色",
            "动作",
            "方法",
            "路径",
            "状态码",
            "结果",
            "耗时(ms)",
            "来源IP",
            "request_id",
        ]
    )
    yield buffer.getvalue()

    for row in rows:
        buffer.seek(0)
        buffer.truncate()
        writer.writerow(
            [
                row.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                row.username or "",
                row.role or "",
                row.action,
                row.method,
                row.path,
                row.status_code,
                row.result,
                row.duration_ms,
                row.client_ip or "",
                row.request_id or "",
            ]
        )
        yield buffer.getvalue()


@router.get("/operation-logs/export")
def export_operation_logs(
    start: str | None = None,
    end: str | None = None,
    user_id: int | None = None,
    action: str | None = None,
    result: str | None = None,
    keyword: str | None = Query(default=None, max_length=80),
    db: Session = Depends(get_db),
    _: User = Depends(admin_only),
) -> StreamingResponse:
    start_dt = _parse_dt(start)
    end_dt = _parse_dt(end)
    if start_dt is None and end_dt is None:
        end_dt = utcnow()
        start_dt = end_dt - timedelta(days=30)

    stmt = select(OperationLog)
    for condition in _filters(start_dt, end_dt, user_id, action, result, keyword):
        stmt = stmt.where(condition)
    rows = db.scalars(
        stmt.order_by(OperationLog.id.desc()).limit(_MAX_EXPORT_ROWS)
    ).all()

    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M")
    return StreamingResponse(
        _csv_stream(rows),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="operation-log-{stamp}.csv"',
        },
    )
