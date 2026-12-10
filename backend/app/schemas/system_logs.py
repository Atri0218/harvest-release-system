from datetime import date, datetime
from typing import Any

from app.schemas.common import APIModel


class OperationLogRecord(APIModel):
    id: int
    request_id: str | None = None
    user_id: int | None = None
    username: str | None = None
    role: str | None = None
    action: str
    method: str
    path: str
    query: str | None = None
    status_code: int
    result: str
    duration_ms: int
    client_ip: str | None = None
    user_agent: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    detail_json: dict[str, Any] | None = None
    created_at: datetime


class DailyBucket(APIModel):
    day: date
    total: int
    failed: int


class ActionBucket(APIModel):
    action: str
    total: int


class SlowBucket(APIModel):
    action: str
    path: str
    total: int
    avg_ms: float


class UserBucket(APIModel):
    username: str
    total: int


class OperationLogStats(APIModel):
    days: list[DailyBucket]
    top_actions: list[ActionBucket]
    top_slow: list[SlowBucket]
    top_users: list[UserBucket]
    total: int
    failed: int
    avg_ms: float
