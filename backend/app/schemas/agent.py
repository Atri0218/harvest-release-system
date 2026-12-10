from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.common import APIModel


class ModelServiceOut(APIModel):
    id: int
    provider: str
    display_name: str
    model_name: str
    base_url: str
    api_key_env: str
    is_default: int
    enabled: int
    key_configured: bool = False


class ModelServiceUpsert(APIModel):
    provider: str = Field(min_length=2, max_length=40)
    display_name: str = Field(min_length=2, max_length=80)
    model_name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=8, max_length=255)
    api_key_env: str = Field(min_length=3, max_length=80)
    enabled: bool = True
    is_default: bool = False


class ModelServiceTestRequest(APIModel):
    prompt: str = Field(default="请只回复：连接正常", max_length=200)


class ModelServiceTestResponse(APIModel):
    success: bool
    message: str
    latency_ms: int | None = None


class AgentConfigOut(APIModel):
    id: int
    agent_key: str
    name: str
    system_prompt: str
    model_service_id: int | None
    temperature: float
    retrieval_enabled: int
    max_steps: int
    timeout_seconds: int
    enabled_tools: list[str]
    enabled: int = 1
    is_default: int
    updated_at: datetime


class AgentConfigUpdate(APIModel):
    name: str = Field(min_length=2, max_length=100)
    system_prompt: str = Field(min_length=10, max_length=10000)
    model_service_id: int | None = None
    temperature: float = Field(default=0.2, ge=0, le=1)
    retrieval_enabled: bool = True
    max_steps: int = Field(default=6, ge=1, le=12)
    timeout_seconds: int = Field(default=30, ge=5, le=120)
    enabled_tools: list[str] = Field(default_factory=list)
    enabled: bool = True


class AgentStepOut(APIModel):
    id: int
    step_no: int
    agent_name: str
    decision: str | None
    tool_name: str | None
    arguments_json: dict[str, Any]
    status: str
    result_summary: str | None
    evidence_refs_json: list[str]
    error_code: str | None
    latency_ms: int | None
    created_at: datetime


class AgentRunRequest(APIModel):
    task: str = Field(min_length=2, max_length=4000)


class AgentRunOut(APIModel):
    id: int
    user_id: int
    task: str
    status: str
    finish_reason: str | None
    answer: str | None
    evidence_refs: list[str]
    steps_count: int
    trace_id: str | None
    total_tokens: int
    started_at: datetime
    ended_at: datetime | None
    steps: list[AgentStepOut] = Field(default_factory=list)


class ConversationOut(APIModel):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime


class ChatMessageOut(APIModel):
    id: int
    conversation_id: int
    role: str
    content: str
    citations_json: list[dict[str, Any]]
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[ChatMessageOut] = Field(default_factory=list)


class ChatMessageRequest(APIModel):
    content: str = Field(min_length=2, max_length=2000)
    conversation_id: int | None = None


class ChatMessageResponse(APIModel):
    conversation: ConversationOut
    message: ChatMessageOut
