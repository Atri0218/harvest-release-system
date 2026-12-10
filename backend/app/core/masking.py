"""脱敏：写库和写日志之前，把凭据类字段挡掉。

原则是「宁可少记，不可漏记」：
- 密码、token、密钥一律整体替换为 ***
- 手机号、身份证保留首尾用于核对身份，中间打码
- 未知字段不动，避免把业务数据改坏
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl

FULL_MASK = "***"

# 出现即整体打码
_SECRET_KEYS = {
    "password",
    "passwd",
    "pwd",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "secret",
    "jwt_secret",
    "api_key",
    "apikey",
    "private_key",
}

# 保留首尾，中间打码
_PARTIAL_KEYS = {"phone", "mobile", "tel", "id_card", "idcard", "cert_no"}

_SECRET_TEXT = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|api_key)\s*[=:]\s*([^\s&,;\"']+)"
)


def _mask_partial(value: str) -> str:
    text = str(value)
    if len(text) <= 4:
        return FULL_MASK
    if len(text) <= 8:
        return f"{text[:1]}{'*' * (len(text) - 2)}{text[-1:]}"
    keep_head, keep_tail = 3, 4
    return f"{text[:keep_head]}{'*' * (len(text) - keep_head - keep_tail)}{text[-keep_tail:]}"


def mask_value(key: str, value: Any) -> Any:
    lowered = key.lower()
    if any(flag in lowered for flag in _SECRET_KEYS):
        return FULL_MASK
    if any(flag in lowered for flag in _PARTIAL_KEYS) and isinstance(value, str):
        return _mask_partial(value)
    return value


def mask_mapping(data: Any, depth: int = 0) -> Any:
    """递归脱敏字典/列表；递归深度上限防止异常结构把栈打穿。"""
    if depth > 4:
        return data
    if isinstance(data, dict):
        return {
            key: mask_value(str(key), mask_mapping(value, depth + 1))
            for key, value in data.items()
        }
    if isinstance(data, list):
        return [mask_mapping(item, depth + 1) for item in data]
    return data


def mask_query_string(raw: str, max_len: int = 500) -> str:
    if not raw:
        return ""
    try:
        pairs = parse_qsl(raw, keep_blank_values=True)
    except ValueError:
        return raw[:max_len]
    # 手工拼接而不是 urlencode：中文参数（如 keyword=黄瓜）保持可读，
    # 只把会破坏结构的 & 转义掉
    segments = []
    for key, value in pairs:
        masked = str(mask_value(key, value)).replace("&", "%26")
        segments.append(f"{key}={masked}")
    return "&".join(segments)[:max_len]


def mask_text(text: str) -> str:
    return _SECRET_TEXT.sub(lambda match: f"{match.group(1)}={FULL_MASK}", text)
