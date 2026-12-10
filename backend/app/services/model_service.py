import os
import time
from typing import Any

from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.agent import ModelService
from app.schemas.agent import ModelServiceTestResponse


def get_default_model_service(db: Session) -> ModelService | None:
    return db.scalar(
        select(ModelService)
        .where(ModelService.enabled == 1)
        .order_by(ModelService.is_default.desc(), ModelService.id)
        .limit(1)
    )


def key_configured(service: ModelService) -> bool:
    return bool(os.getenv(service.api_key_env, ""))


def create_openai_client(
    service: ModelService,
    *,
    timeout_seconds: float = 45,
) -> OpenAI:
    api_key = os.getenv(service.api_key_env, "")
    if not api_key:
        raise AppError(
            "MODEL_KEY_MISSING",
            f"环境变量 {service.api_key_env} 未配置",
            502,
        )
    return OpenAI(
        api_key=api_key,
        base_url=service.base_url,
        timeout=timeout_seconds,
        # DashScope 偶发断连、429 或 5xx 时由 SDK 自动重试一次；
        # 不重试业务参数错误，避免重复工具执行。
        max_retries=1,
    )


def test_model_service(db: Session, service: ModelService, prompt: str) -> ModelServiceTestResponse:
    started = time.perf_counter()
    try:
        client = create_openai_client(service)
        completion = client.chat.completions.create(
            model=service.model_name,
            temperature=0,
            max_tokens=32,
            messages=[{"role": "user", "content": prompt}],
        )
        content = completion.choices[0].message.content or ""
        return ModelServiceTestResponse(
            success=True,
            message=content.strip() or "模型已响应",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    except AppError:
        raise
    except Exception as exc:
        raise AppError(
            "MODEL_UNAVAILABLE",
            "模型服务连接失败，请检查模型名称、接口地址和密钥",
            502,
            {"model": service.model_name},
        ) from exc


def tool_result_summary(value: Any, limit: int = 900) -> str:
    import json

    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else f"{text[:limit]}…"


__all__ = [
    "create_openai_client",
    "get_default_model_service",
    "key_configured",
    "test_model_service",
    "tool_result_summary",
]
