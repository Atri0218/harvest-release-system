"""Agent 运行时：创建运行记录、收尾、序列化给前端。"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agents.context import RunContext
from app.agents.tracing import TraceSession, start
from app.models.agent import AgentRun, AgentStep
from app.models.system import User


def start_run(
    db: Session,
    user: User,
    *,
    task: str,
    agent_type: str,
    trace_name: str,
    max_seconds: int | None = None,
    max_tool_calls: int | None = None,
) -> tuple[AgentRun, RunContext, TraceSession]:
    run = AgentRun(user_id=user.id, task=task, agent_type=agent_type, status="running")
    db.add(run)
    db.commit()
    db.refresh(run)
    ctx = RunContext(db=db, user=user, run=run)
    if max_seconds:
        ctx.deadline = time.monotonic() + max_seconds
    if max_tool_calls:
        ctx.max_tool_calls = max_tool_calls
    trace = start(trace_name, {"task": task, "user": user.username, "run_id": run.id})
    return run, ctx, trace


def finish_run(
    ctx: RunContext,
    trace: TraceSession,
    *,
    status: str,
    finish_reason: str,
    answer: str | None,
    extra: dict[str, Any] | None = None,
) -> None:
    ctx.finish(status=status, finish_reason=finish_reason, answer=answer)
    ctx.run.trace_id = (trace.run_id or "")[:40] or None
    ctx.run.trace_url = trace.url
    ctx.db.commit()
    payload = {
        "answer": answer,
        "finish_reason": finish_reason,
        "tool_calls": ctx.tool_calls,
        "steps": ctx.run.steps_count,
    }
    if extra:
        payload.update(extra)
    trace.finish(payload, error=None if status == "succeeded" else finish_reason)


def serialize_run(db: Session, run: AgentRun) -> dict[str, Any]:
    steps = db.scalars(
        select(AgentStep).where(AgentStep.run_id == run.id).order_by(AgentStep.step_no)
    ).all()
    return {
        "id": run.id,
        "task": run.task,
        "agent_type": run.agent_type,
        "status": run.status,
        "finish_reason": run.finish_reason,
        "answer": run.answer,
        "evidence_refs": run.evidence_refs or [],
        "steps_count": run.steps_count,
        "trace_id": run.trace_id,
        "trace_url": run.trace_url,
        "total_tokens": run.total_tokens,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "ended_at": run.ended_at.isoformat() if run.ended_at else None,
        "steps": [
            {
                "step_no": s.step_no,
                "agent_name": s.agent_name,
                "decision": s.decision,
                "tool_name": s.tool_name,
                "arguments": s.arguments_json or {},
                "status": s.status,
                "result_summary": s.result_summary,
                "error_code": s.error_code,
                "latency_ms": s.latency_ms,
                "evidence_refs": s.evidence_refs_json or [],
            }
            for s in steps
        ],
    }


def load_run(db: Session, run_id: int, user: User) -> AgentRun:
    from app.core.exceptions import AppError

    run = db.scalar(
        select(AgentRun).where(AgentRun.id == run_id).options(selectinload(AgentRun.steps))
    )
    if run is None or (user.role != "admin" and run.user_id != user.id):
        raise AppError("AGENT_RUN_NOT_FOUND", "运行记录不存在", 404)
    return run


__all__ = ["finish_run", "load_run", "serialize_run", "start_run"]
