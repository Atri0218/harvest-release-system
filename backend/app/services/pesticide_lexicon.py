"""农药名称词表与口语错字归一化。

解决的问题：语音识别或手写会把「吡虫啉」写成「比虫林」，
字符层面毫无交集，BM25 与 LIKE 都匹配不上，模型也只能干瞪眼。
这里用拼音把「同音不同字」的写法映射回标准名，做三层兜底的中间层：
    原文 → 拼音归一化 → 标准名 → 工具按标准名查询。

注意：本模块只做「名称归一化」，不改写用户原话，
原文始终随施药记录落到 raw_text，保证可追溯。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from pypinyin import Style, lazy_pinyin
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.business import PesticideRegistration

# 常见商品名/别名 → 标准名。别名本身不参与字面匹配，只通过拼音与直接命中生效。
ALIASES: dict[str, tuple[str, ...]] = {
    "吡虫啉": ("咪蚜胺", "一遍净", "蚜虱净", "大功臣"),
    "啶虫脒": ("莫比朗", "乙虫脒"),
    "高效氯氟氰菊酯": ("功夫菊酯", "功夫", "三氟氯氰菊酯"),
    "苯醚甲环唑": ("世高", "噁醚唑"),
    "嘧霉胺": ("施佳乐", "二甲嘧啶胺"),
    "霜脲氰": ("克露", "霜疫清"),
    "烯酰吗啉": ("安克", "烯酰吗啉锰锌"),
    "多菌灵": ("棉萎灵", "苯并咪唑44号"),
    "阿维菌素": ("爱福丁", "阿巴丁", "7051杀虫素"),
    "甲氨基阿维菌素苯甲酸盐": ("甲维盐", "甲氨基阿维菌素", "甲维盐苯甲酸盐"),
}

# 剂型、含量等修饰词，比对前先剥掉，避免「吡虫啉乳油」被算成不同名称
_FORMULATION = re.compile(
    r"\d+(?:\.\d+)?%|"
    r"(?:乳油|可湿性粉剂|悬浮剂|水分散粒剂|微乳剂|水乳剂|水剂|粉剂|颗粒剂|"
    r"微囊悬浮剂|可溶液剂|悬浮种衣剂|乳剂|油剂|烟剂|种衣剂)"
)
_CJK_RUN = re.compile(r"[\u3400-\u9fff]+")
_NON_ALNUM = re.compile(r"[^a-z0-9]")

WHOLE_THRESHOLD = 0.72  # 整串输入（工具参数）判定为同一药名的下限
SCAN_THRESHOLD = 0.82  # 从长句中抽取药名片段的门槛，更高以防误伤口语词
MIN_GAP = 0.03  # 第一候选与第二候选的最小差距，避免多药名混淆时乱纠


@dataclass(frozen=True)
class Entry:
    name: str
    reg_no: str | None
    aliases: tuple[str, ...]
    pinyin: str
    initials: str

    @property
    def keys(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


@dataclass(frozen=True)
class Correction:
    original: str
    standard: str
    score: float
    method: str  # exact / alias / pinyin

    @property
    def changed(self) -> bool:
        return self.original != self.standard

    def as_dict(self) -> dict[str, object]:
        return {
            "original": self.original,
            "standard": self.standard,
            "score": round(self.score, 3),
            "method": self.method,
        }


def _pinyin(text: str) -> tuple[str, str]:
    full = "".join(lazy_pinyin(text))
    initials = "".join(lazy_pinyin(text, style=Style.FIRST_LETTER))
    return _NON_ALNUM.sub("", full), _NON_ALNUM.sub("", initials)


def _clean(text: str) -> str:
    return _FORMULATION.sub("", text or "").strip()


def make_entry(name: str, reg_no: str | None = None) -> Entry:
    full, initials = _pinyin(name)
    return Entry(
        name=name,
        reg_no=reg_no,
        aliases=ALIASES.get(name, ()),
        pinyin=full,
        initials=initials,
    )


def load_entries(db: Session) -> list[Entry]:
    """从登记证表构建词表，未吊销的药剂才参与归一化。"""
    rows = db.scalars(
        select(PesticideRegistration)
        .where(PesticideRegistration.revoked_at.is_(None))
        .order_by(PesticideRegistration.pesticide_name)
    ).all()
    seen: dict[str, Entry] = {}
    for row in rows:
        if row.pesticide_name in seen:
            continue
        seen[row.pesticide_name] = make_entry(row.pesticide_name, row.registration_no)
    return list(seen.values())


def _score(span: str, entry: Entry) -> float:
    """拼音相似度：全拼为主、首字母为辅，长度差做轻微惩罚。"""
    if span == entry.name or span in entry.aliases:
        return 1.0
    span_full, span_initials = _pinyin(span)
    if not span_full:
        return 0.0
    whole = SequenceMatcher(None, span_full, entry.pinyin).ratio()
    initials = SequenceMatcher(None, span_initials, entry.initials).ratio()
    longest = max(len(span), len(entry.name), 1)
    length_factor = 1 - abs(len(span) - len(entry.name)) / longest
    return round((0.55 * whole + 0.45 * initials) * (0.85 + 0.15 * length_factor), 4)


def _rank(entries: list[Entry], span: str) -> list[tuple[Entry, float]]:
    scored = [(entry, _score(span, entry)) for entry in entries]
    return sorted(scored, key=lambda item: item[1], reverse=True)


def best_match(entries: list[Entry], span: str) -> tuple[Entry, float] | None:
    ranked = _rank(entries, span)
    if not ranked:
        return None
    entry, score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    if score < WHOLE_THRESHOLD or score - second < MIN_GAP:
        return None
    return entry, score


def correct(entries: list[Entry], name: str) -> Correction | None:
    """整串药名归一化；已经是标准名时返回 method=exact 但不标记为改写。"""
    cleaned = _clean(name)
    if not cleaned:
        return None
    for entry in entries:
        if cleaned == entry.name:
            return Correction(cleaned, entry.name, 1.0, "exact")
        if cleaned in entry.aliases:
            return Correction(cleaned, entry.name, 0.98, "alias")
    hit = best_match(entries, cleaned)
    if hit is None:
        return None
    entry, score = hit
    return Correction(cleaned, entry.name, score, "pinyin")


def correct_name(db: Session, name: str) -> Correction | None:
    return correct(load_entries(db), name)


def scan(entries: list[Entry], text: str) -> list[Correction]:
    """从一段口语里找出疑似药名片段，贪心取不重叠的最高分。"""
    if not text:
        return []
    lengths = sorted({len(entry.name) for entry in entries})
    widths = {length + delta for length in lengths for delta in (-1, 0, 1) if length + delta >= 2}
    hits: list[tuple[int, int, Correction]] = []
    for run in _CJK_RUN.finditer(text):
        chunk = run.group()
        for start in range(len(chunk)):
            for width in widths:
                span = chunk[start : start + width]
                if len(span) != width:
                    continue
                ranked = _rank(entries, span)
                if not ranked:
                    continue
                entry, score = ranked[0]
                second = ranked[1][1] if len(ranked) > 1 else 0.0
                if score < SCAN_THRESHOLD or score - second < MIN_GAP:
                    continue
                if span == entry.name or entry.name in span:
                    continue  # 标准名已在片段中出现，无需纠正（如「了吡虫啉」「多菌灵乳」）
                method = "alias" if span in entry.aliases else "pinyin"
                hits.append(
                    (
                        run.start() + start,
                        run.start() + start + width,
                        Correction(span, entry.name, score, method),
                    )
                )
    hits.sort(key=lambda item: item[2].score, reverse=True)
    used: list[tuple[int, int]] = []
    picked: list[Correction] = []
    for start, end, correction in hits:
        if any(start < busy_end and end > busy_start for busy_start, busy_end in used):
            continue
        used.append((start, end))
        picked.append(correction)
    return picked


def scan_text(db: Session, text: str) -> list[Correction]:
    return scan(load_entries(db), text)


def precheck_note(db: Session, text: str) -> str | None:
    """生成给模型看的预处理提示；无可纠正项时返回 None。"""
    corrections = [item for item in scan_text(db, text) if item.changed]
    if not corrections:
        return None
    pairs = "、".join(f"「{item.original}」→「{item.standard}」" for item in corrections)
    return (
        "[系统预处理] 用户原话中的药名疑似存在同音错字："
        f"{pairs}。请优先按标准名调用 get_pesticide_registration 核对登记信息，"
        "并在答复中说明已做自动纠正。用户原话仍按原文保存，不要改写 raw_text。"
    )


__all__ = [
    "ALIASES",
    "Correction",
    "Entry",
    "best_match",
    "correct",
    "correct_name",
    "load_entries",
    "make_entry",
    "precheck_note",
    "scan",
    "scan_text",
]
