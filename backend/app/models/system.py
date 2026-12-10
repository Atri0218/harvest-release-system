from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.mixins import utcnow


class User(Base):
    __tablename__ = "t_user"
    __table_args__ = (Index("ix_user_role_base", "role", "base_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    base_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("t_base.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[int] = mapped_column(TINYINT, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utcnow,
        nullable=False,
    )


class OperationLog(Base):
    """用户行为流水：谁、什么时候、对哪个动作、从哪来、结果如何。

    与 t_audit_log 的分工：这张表记录「访问与操作行为」，写入频率高、
    按时间淘汰；t_audit_log 记录「业务对象被改成什么」，低频且长期保留。
    """

    __tablename__ = "t_operation_log"
    __table_args__ = (
        Index("ix_oplog_created", "created_at"),
        Index("ix_oplog_user_created", "user_id", "created_at"),
        Index("ix_oplog_action_created", "action", "created_at"),
        Index("ix_oplog_result_created", "result", "created_at"),
        Index("ix_oplog_request", "request_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    request_id: Mapped[str | None] = mapped_column(String(40))
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    username: Mapped[str | None] = mapped_column(String(50))
    role: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    query: Mapped[str | None] = mapped_column(String(500))
    status_code: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    result: Mapped[str] = mapped_column(String(20), default="success", nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    client_ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utcnow,
        nullable=False,
    )
