from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DATETIME,
    DECIMAL,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.mixins import utcnow


class ModelService(Base):
    __tablename__ = "t_model_service"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    base_url: Mapped[str] = mapped_column(String(255), nullable=False)
    api_key_env: Mapped[str] = mapped_column(String(80), nullable=False)
    is_default: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


class AgentConfiguration(Base):
    __tablename__ = "t_agent_configuration"
    __table_args__ = (
        Index("ix_t_agent_configuration_agent_key", "agent_key", unique=True),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    agent_key: Mapped[str] = mapped_column(
        String(40), default="supervisor", nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    model_service_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("t_model_service.id", ondelete="SET NULL"),
    )
    temperature: Mapped[float] = mapped_column(DECIMAL(3, 2), default=0.20, nullable=False)
    retrieval_enabled: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    max_steps: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    enabled_tools: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    enabled: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_default: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )


class AgentRun(Base):
    __tablename__ = "t_agent_run"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    task: Mapped[str] = mapped_column(Text, nullable=False)
    agent_type: Mapped[str] = mapped_column(
        String(30), default="supervisor", nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)
    finish_reason: Mapped[str | None] = mapped_column(String(40))
    answer: Mapped[str | None] = mapped_column(Text)
    evidence_refs: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    steps_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(40), index=True)
    trace_url: Mapped[str | None] = mapped_column(String(255))
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DATETIME)

    steps: Mapped[list["AgentStep"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )


class AgentStep(Base):
    __tablename__ = "t_agent_step"
    __table_args__ = (Index("ix_agent_step_run_no", "run_id", "step_no"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_agent_run.id", ondelete="CASCADE"),
        nullable=False,
    )
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(40), nullable=False)
    decision: Mapped[str | None] = mapped_column(Text)
    tool_name: Mapped[str | None] = mapped_column(String(80))
    arguments_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    result_summary: Mapped[str | None] = mapped_column(Text)
    evidence_refs_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(50))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    run: Mapped[AgentRun] = relationship(back_populates="steps")


class ChatConversation(Base):
    __tablename__ = "t_chat_conversation"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DATETIME,
        default=utcnow,
        onupdate=utcnow,
        nullable=False,
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
    )


class ChatMessage(Base):
    __tablename__ = "t_chat_message"
    __table_args__ = (Index("ix_chat_message_conversation", "conversation_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("t_chat_conversation.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON,
        default=list,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)

    conversation: Mapped[ChatConversation] = relationship(back_populates="messages")


class AgentPendingAction(Base):
    """写操作的两阶段确认记录：prepare 生成，confirm 执行，支持撤销。"""
    __tablename__ = "t_agent_pending_action"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(80), nullable=False)
    action_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    preview_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    undo_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DATETIME)
    executed_at: Mapped[datetime | None] = mapped_column(DATETIME)
    executed_by: Mapped[str | None] = mapped_column(String(50))
    undone_at: Mapped[datetime | None] = mapped_column(DATETIME)


class AgentArtifact(Base):
    """智能体产出的文件（核验报告、台账导出）。

    下载是对象级权限，不能只靠"文件名猜不到"：每条记录绑定生成它的运行与账号，
    下载时按归属人/管理员校验，避免任意登录用户拿到别人的报告。
    """

    __tablename__ = "t_agent_artifact"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(40), default="report", nullable=False)
    run_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME, default=utcnow, nullable=False)
