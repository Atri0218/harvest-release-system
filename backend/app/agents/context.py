"""Agent 运行上下文：预算、步骤记录、证据汇总。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.settings import settings
from app.models.agent import AgentRun, AgentStep
from app.models.system import User


@dataclass
class ToolCallRecord:
    tool_name: str
    arguments: dict[str, Any]
    ok: bool
    result: Any
    error_code: str | None = None
    latency_ms: int = 0


@dataclass
class RunContext:
    db: Session
    user: User
    run: AgentRun
    max_tool_calls: int = field(default_factory=lambda: settings.agent_tool_max_calls)
    deadline: float = field(default_factory=lambda: time.monotonic() + settings.agent_max_seconds)

    tool_calls: int = 0
    tokens: int = 0
    evidence: list[str] = field(default_factory=list)
    observations: list[ToolCallRecord] = field(default_factory=list)
    _step_no: int = 0

    # -- 预算 -------------------------------------------------------------
    @property
    def budget_left(self) -> int:
        return max(self.max_tool_calls - self.tool_calls, 0)

    @property
    def timed_out(self) -> bool:
        return time.monotonic() > self.deadline

    # -- 记录 -------------------------------------------------------------
    def next_step_no(self) -> int:
        self._step_no += 1
        return self._step_no

    def record_step(
        self,
        *,
        agent_name: str,
        decision: str | None,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        status: str = "ok",
        result_summary: str | None = None,
        evidence_refs: list[str] | None = None,
        error_code: str | None = None,
        latency_ms: int | None = None,
    ) -> AgentStep:
        step = AgentStep(
            run_id=self.run.id,
            step_no=self.next_step_no(),
            agent_name=agent_name,
            decision=decision,
            tool_name=tool_name,
            arguments_json=arguments or {},
            status=status,
            result_summary=result_summary,
            evidence_refs_json=evidence_refs or [],
            error_code=error_code,
            latency_ms=latency_ms,
        )
        self.db.add(step)
        self.db.flush()
        if evidence_refs:
            for ref in evidence_refs:
                if ref not in self.evidence:
                    self.evidence.append(ref)
        return step

    def observe(self, record: ToolCallRecord) -> None:
        self.tool_calls += 1
        self.observations.append(record)

    def finish(self, *, status: str, finish_reason: str, answer: str | None) -> None:
        self.run.status = status
        self.run.finish_reason = finish_reason
        self.run.answer = answer
        self.run.steps_count = self._step_no
        self.run.evidence_refs = list(self.evidence)
        self.run.total_tokens = self.tokens
        self.run.ended_at = datetime.utcnow()
