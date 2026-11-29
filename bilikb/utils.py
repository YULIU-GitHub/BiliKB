"""通用工具：文本归一化、FTS 分词、时间格式、控制台编码。"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from typing import Any, List, Optional, Sequence

_CJK_RANGES = (
    (0x4E00, 0x9FFF),
    (0x3400, 0x4DBF),
    (0xF900, 0xFAFF),
    (0x3040, 0x30FF),  # 日文假名，B 站课程偶尔出现
)


def is_cjk(char: str) -> bool:
    code = ord(char)
    return any(start <= code <= end for start, end in _CJK_RANGES)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def format_duration(seconds: Any) -> str:
    try:
        total = int(max(0, float(seconds)))
    except (TypeError, ValueError):
        return "未知"
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}小时{m:02d}分"
    if m:
        return f"{m}分{s:02d}秒"
    return f"{s}秒"


def format_timestamp(seconds: Any) -> str:
    try:
        total = int(max(0, float(seconds)))
    except (TypeError, ValueError):
        return ""
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def json_dumps(data: Any, *, indent: Optional[int] = None) -> str:
    return json.dumps(data, ensure_ascii=False, indent=indent, default=str)


def to_fts_text(text: str) -> str:
    """把中文逐字拆开、英文按词保留，供 unicode61 FTS5 使用。

    这样 ``MATCH '"线 性 代 数"'`` 可以精确匹配中文子串；
    英文 token 统一小写。
    """
    if not text:
        return ""
    pieces: List[str] = []
    buffer: List[str] = []

    def flush() -> None:
        if buffer:
            token = "".join(buffer).lower()
            if token:
                pieces.append(token)
            buffer.clear()

    for char in str(text):
        if is_cjk(char):
            flush()
            pieces.append(char)
        elif char.isalnum() or char == "_":
            buffer.append(char)
        else:
            flush()
    flush()
    return " ".join(pieces)


def _fallback_terms(text: str) -> List[str]:
    terms: List[str] = []
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        terms.append(run)
    for word in re.findall(r"[A-Za-z][A-Za-z0-9_+#\.\-]{1,}", text):
        terms.append(word)
    return terms


_STOPWORDS = {
    "我",
    "你",
    "他",
    "她",
    "它",
    "我们",
    "你们",
    "他们",
    "的",
    "了",
    "吗",
    "呢",
    "啊",
    "呀",
    "吧",
    "是",
    "有",
    "在",
    "和",
    "与",
    "及",
    "或",
    "什么",
    "哪些",
    "哪个",
    "怎么",
    "怎样",
    "如何",
    "为什么",
    "多少",
    "请问",
    "请",
    "帮",
    "帮我",
    "告诉",
    "告诉我",
    "一下",
    "关于",
    "内容",
    "课程",
    "视频",
    "知识",
    "学过",
    "学习",
    "学到",
    "讲了",
    "讲解",
    "介绍",
    "总结",
    "整理",
    "查",
    "找",
    "看",
    "说",
    "可以",
    "能",
    "能否",
    "是否",
    "里",
    "中",
    "这个",
    "那个",
    "这些",
    "那些",
    "还有",
    "以及",
    "就是",
    "主要",
    "重点",
    "是什么",
    "什么是",
    "讲了什么",
    "说了什么",
    "什么内容",
    "哪些内容",
    "我学过什么",
    "我学过哪些",
    "我学过",
    "吗",
    "呢",
}


def extract_query_terms(query: str) -> List[str]:
    """从自然语言问题里抽取检索词。

    优先用 jieba 分词；不可用时退化为中文连续段 / 英文单词。
    """
    if not query:
        return []
    text = re.sub(r"https?://\S+", " ", str(query))
    text = re.sub(r"\bBV[0-9A-Za-z]{10}\b", " ", text)
    text = re.sub(r"[，。！？、；：,.!?;:（）()\[\]【】\"'“”‘’]+", " ", text)

    candidates: List[str] = []
    try:
        import logging

        import jieba  # type: ignore

        jieba.setLogLevel(logging.WARNING)
        for word in jieba.cut_for_search(text):
            word = word.strip()
            if word:
                candidates.append(word)
    except Exception:
        candidates = _fallback_terms(text)

    if not candidates:
        candidates = _fallback_terms(text)

    terms: List[str] = []
    seen = set()
    for word in candidates:
        lowered = word.lower()
        if lowered in _STOPWORDS:
            continue
        if len(word) < 2:
            continue
        if word.isdigit():
            continue
        if lowered not in seen:
            seen.add(lowered)
            terms.append(word)
    if not terms:
        # 最后兜底：保留长度 >=2 的中文连续段。
        for run in re.findall(r"[\u4e00-\u9fff]{2,}", text):
            if run not in seen and run not in _STOPWORDS:
                seen.add(run)
                terms.append(run)
    return terms[:12]


def build_fts_match(terms: Sequence[str]) -> str:
    """构造 FTS5 MATCH 表达式；每个词做连续短语匹配。"""
    phrases: List[str] = []
    for term in terms:
        tokens = [token for token in to_fts_text(term).split() if token]
        if not tokens:
            continue
        # 双引号转义：FTS5 字符串里用两个双引号表示一个。
        phrase = " ".join(tokens).replace('"', '""')
        phrases.append(f'"{phrase}"')
    return " OR ".join(phrases)


def make_excerpt(text: str, terms: Sequence[str], width: int = 280) -> str:
    """围绕命中的检索词生成摘录。"""
    if not text:
        return ""
    clean = re.sub(r"\s+", " ", str(text)).strip()
    if len(clean) <= width:
        return clean
    lower = clean.lower()
    position = -1
    for term in terms:
        if not term:
            continue
        index = lower.find(str(term).lower())
        if index >= 0 and (position < 0 or index < position):
            position = index
    if position < 0:
        start = 0
    else:
        start = max(0, position - width // 3)
    end = min(len(clean), start + width)
    if end < len(clean):
        # 尽量在句号处收尾。
        window = clean[start:end]
        cut = max(window.rfind("。"), window.rfind("！"), window.rfind("？"), window.rfind(". "))
        if cut > width // 2:
            end = start + cut + 1
    excerpt = clean[start:end]
    if start > 0:
        excerpt = "…" + excerpt
    if end < len(clean):
        excerpt = excerpt + "…"
    return excerpt


def clamp_summary(text: str, max_chars: int) -> str:
    """把过长的简介截断到 max_chars 左右，尽量保持句子完整。"""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= max_chars:
        return text
    limit = max(50, max_chars - 1)
    window = text[:limit]
    cut = -1
    for mark in ("。", "！", "？", "；", ".", "!", "?", ";"):
        cut = max(cut, window.rfind(mark))
    if cut >= int(limit * 0.6):
        return window[: cut + 1]
    return window.rstrip() + "…"


def ensure_utf8_console() -> None:
    """Windows 控制台默认 GBK，统一改成 UTF-8 输出，避免中文乱码。"""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def safe_slice(text: str, limit: int, suffix: str = "…") -> str:
    if not text:
        return ""
    text = str(text)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(suffix))] + suffix
