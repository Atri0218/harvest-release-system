"""提示词里需要的实时上下文。

模型不知道「今天」是哪天，口语里的「昨天」「前天」「这个月」只能靠猜，
跨月、跨年时会把施药日期算错，进而影响安全间隔期判定。
统一在这里生成日期口径，供三个 Agent 复用。
"""

from __future__ import annotations

from datetime import date

_WEEKDAYS = "一二三四五六日"


def today_hint(today: date | None = None) -> str:
    day = today or date.today()
    return (
        f"【时间基准】今天是 {day.isoformat()}（星期{_WEEKDAYS[day.weekday()]}）。"
        "用户说「今天」「昨天」「前天」「上周三」「这个月」等相对时间时，"
        "一律按这一行换算成绝对日期；不要凭训练记忆猜测日期。"
    )


__all__ = ["today_hint"]
