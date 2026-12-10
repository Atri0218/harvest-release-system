import os
import time
import re

from openai import OpenAI

from app.core.exceptions import AppError
from app.core.settings import settings
from app.schemas.knowledge import AskResponse, Citation
from app.services.retrieval_service import search_knowledge
from app.models.system import User
from sqlalchemy.orm import Session


SYSTEM_PROMPT = """你是基地采收放行系统的资料问答助手。
只能依据本轮提供资料回答，不得编造制度、登记证或检测结果。
每个关键结论必须使用 [c1] 这样的引用标记，引用编号必须来自本轮上下文。
资料不足时明确回答“当前入库资料不足以支持该结论”。
不得给出“本批次允许放行”的直接业务决定；放行必须由系统规则和 QC 人工完成。"""


def ask_knowledge(
    db: Session,
    question: str,
    *,
    top_k: int,
    user: User,
    mode: str | None = None,
) -> AskResponse:
    started = time.perf_counter()
    chunks = search_knowledge(db, question, top_k=top_k, user=user, mode=mode)
    if not chunks:
        return AskResponse(
            answer="当前入库资料不足以支持该结论。",
            citations=[],
            finish_reason="insufficient_evidence",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    used_chars = 0
    context_blocks: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        block = (
            f"[c{index}] 文档：{chunk.document_title}，"
            f"片段：{chunk.chunk_no}，页码：{chunk.page_no or '无'}\n{chunk.content}"
        )
        if used_chars + len(block) > settings.rag_max_context_chars:
            break
        used_chars += len(block)
        context_blocks.append(block)
    api_key = os.getenv(settings.chat_api_key_env, "")
    if not api_key:
        raise AppError(
            "MODEL_UNAVAILABLE",
            f"未配置模型密钥环境变量 {settings.chat_api_key_env}",
            502,
        )
    try:
        client = OpenAI(
            api_key=api_key,
            base_url=settings.chat_base_url,
            timeout=45,
            max_retries=0,
        )
        context_text = "\n\n".join(context_blocks)
        completion = client.chat.completions.create(
            model=settings.chat_model,
            temperature=0.1,
            max_tokens=1400,
            extra_body={"enable_thinking": False},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"资料如下：\n\n{context_text}\n\n问题：{question}",
                },
            ],
        )
        answer = (completion.choices[0].message.content or "").strip()
    except Exception as exc:
        raise AppError(
            "MODEL_UNAVAILABLE",
            "问答模型调用失败，独立检索仍可使用",
            502,
            {"model": settings.chat_model},
        ) from exc
    known_ids = {f"c{index}" for index in range(1, len(context_blocks) + 1)}
    cited_ids = set(re.findall(r"\[(c\d+)\]", answer))
    if not cited_ids or not cited_ids.issubset(known_ids):
        raise AppError(
            "INSUFFICIENT_EVIDENCE",
            "模型未返回有效引用，已丢弃回答",
            422,
        )
    citations = [
        Citation(**chunk.model_dump(), citation_id=f"c{index}")
        for index, chunk in enumerate(chunks[: len(context_blocks)], start=1)
        if f"c{index}" in cited_ids
    ]
    return AskResponse(
        answer=answer,
        citations=citations,
        model=settings.chat_model,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
