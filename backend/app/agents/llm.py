"""统一的模型调用封装：文本对话、JSON 决策、图片识别。"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.settings import settings
from app.models.agent import ModelService
from app.services.model_service import create_openai_client, get_default_model_service


@dataclass
class LLMReply:
    content: str
    tokens: int


class LLM:
    def __init__(
        self,
        db: Session,
        *,
        temperature: float = 0.1,
        service: ModelService | None = None,
    ) -> None:
        service = service or get_default_model_service(db)
        if service is None:
            raise AppError("MODEL_NOT_CONFIGURED", "未配置可用的模型服务", 503)
        self.service = service
        self.temperature = temperature
        self.client = create_openai_client(service, timeout_seconds=settings.agent_max_seconds)

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 900,
        temperature: float | None = None,
    ) -> LLMReply:
        try:
            completion = self.client.chat.completions.create(
                model=self.service.model_name,
                temperature=self.temperature if temperature is None else temperature,
                max_tokens=max_tokens,
                messages=messages,
            )
        except Exception as exc:  # 网络/额度/模型名错误统一收敛
            raise AppError(
                "MODEL_UNAVAILABLE",
                "模型服务不可用，请稍后重试",
                502,
                {"reason": str(exc)[:200]},
            ) from exc
        content = completion.choices[0].message.content or ""
        tokens = getattr(completion.usage, "total_tokens", 0) or 0
        return LLMReply(content=content.strip(), tokens=tokens)

    def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        max_tokens: int = 1200,
        temperature: float | None = 0.2,
    ) -> tuple[str, list[dict[str, Any]], int]:
        """带工具的一轮对话：返回 (正文, 工具调用列表, tokens)。

        工具调用由模型自己决定，网关只负责校验与执行——
        「模型选工具、选参数」这条要在 LangSmith Trace 里看得见。
        """
        if not tools:
            reply = self.chat(messages, max_tokens=max_tokens, temperature=temperature)
            return reply.content, [], reply.tokens
        try:
            completion = self.client.chat.completions.create(
                model=self.service.model_name,
                temperature=self.temperature if temperature is None else temperature,
                max_tokens=max_tokens,
                messages=messages,
                tools=tools,
                tool_choice="auto",
            )
        except Exception as exc:
            raise AppError(
                "MODEL_UNAVAILABLE",
                "模型服务不可用，请稍后重试",
                502,
                {"reason": str(exc)[:200]},
            ) from exc
        message = completion.choices[0].message
        calls: list[dict[str, Any]] = []
        for call in message.tool_calls or []:
            raw = call.function.arguments or "{}"
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = {"__raw__": raw}
            calls.append({"id": call.id, "name": call.function.name, "arguments": parsed, "raw": raw})
        tokens = getattr(completion.usage, "total_tokens", 0) or 0
        return (message.content or "").strip(), calls, tokens

    def json(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 700,
    ) -> tuple[dict[str, Any], int]:
        reply = self.chat(messages, max_tokens=max_tokens, temperature=0.0)
        return extract_json(reply.content), reply.tokens

    def vision(self, image_bytes: bytes, prompt: str, *, mime: str = "image/png") -> LLMReply:
        """图片转文字：用多模态模型识别单据，后续仍走文本链路。"""
        encoded = base64.b64encode(image_bytes).decode("ascii")
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{encoded}"},
                    },
                ],
            }
        ]
        try:
            completion = self.client.chat.completions.create(
                model=settings.chat_vl_model,
                temperature=0.0,
                max_tokens=700,
                messages=messages,
            )
        except Exception as exc:
            raise AppError(
                "VISION_UNAVAILABLE",
                "图片识别服务不可用，可改用文字输入",
                502,
                {"reason": str(exc)[:200]},
            ) from exc
        content = completion.choices[0].message.content or ""
        tokens = getattr(completion.usage, "total_tokens", 0) or 0
        return LLMReply(content=content.strip(), tokens=tokens)


def extract_json(text: str) -> dict[str, Any]:
    """从模型输出中提取 JSON 对象，容忍 Markdown 代码块与前后说明文字。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"```\s*$", "", cleaned).strip()
    try:
        value = json.loads(cleaned)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        try:
            value = json.loads(match.group(0))
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    raise AppError("MODEL_BAD_JSON", "模型未返回可解析的决策结果", 502, {"raw": text[:300]})


__all__ = ["LLM", "LLMReply", "extract_json"]
