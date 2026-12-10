from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.core.masking import mask_mapping
from app.core.request_context import current_request_id
from app.models.business import AuditLog
from app.models.system import User


def _current_trace_id() -> str | None:
    value = current_request_id()
    return None if value == "-" else value[:40]


def write_audit(
    db: Session,
    user: User | None = None,
    *,
    username: str | None = None,
    action: str,
    entity_type: str,
    entity_id: int | str | None,
    detail: dict[str, Any] | None = None,
) -> None:
    """追加一条业务审计。

    user 为空时用 username 记录（登录失败这类还没有身份的场景）；
    trace_id 自动取当前请求的 request_id，调用方不需要传。
    """
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            username=user.username if user else username,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            detail_json=jsonable_encoder(mask_mapping(detail or {})),
            trace_id=_current_trace_id(),
        )
    )
