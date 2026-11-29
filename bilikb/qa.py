"""M4 检索 + LLM 问答：带出处、可降级。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .db import Database
from .errors import LLMError
from .llm import LLMClient
from .models import SearchHit

QA_SYSTEM_PROMPT = """你是“哔知库”的课程知识助手。你只能依据下面提供的本地课程资料回答问题。
要求：
1. 不要使用资料以外的知识，不要编造课程内容。
2. 回答必须带出处：课程标题、BV 号/分 P；如果资料里有时间戳或章节，一并标注。
3. 资料不足时明确说“知识库里没有找到足够信息”，并建议用户先入库相关课程。
4. 用中文回答，简洁、分点，适合在微信里阅读。"""


@dataclass
class QAAnswer:
    text: str
    hits: List[SearchHit] = field(default_factory=list)
    cited_ids: List[str] = field(default_factory=list)
    used_llm: bool = False


class QAService:
    def __init__(self, config, db: Database, llm: LLMClient):
        self.config = config
        self.db = db
        self.llm = llm

    def answer(
        self,
        question: str,
        user_id: str = "",
        top_k: Optional[int] = None,
        use_llm: bool = True,
    ) -> QAAnswer:
        question = (question or "").strip()
        if not question:
            return QAAnswer(text="请输入你想问的问题。")
        limit = int(top_k or self.config.llm.qa_top_k)
        hits = self.db.search_courses(question, top_k=limit)
        if not hits:
            text = (
                f"知识库里还没有找到与「{question}」相关的课程。\n"
                "你可以直接发送 B 站课程链接，我会先整理入库，然后再回答。"
            )
            self.db.log_qa(user_id, question, text, [])
            return QAAnswer(text=text, hits=[], cited_ids=[], used_llm=False)

        if not use_llm:
            answer = self._fallback_answer(question, hits)
            reference = self._references(hits)
            if reference:
                answer = answer + "\n\n" + reference
            cited = [hit.course.id for hit in hits]
            self.db.log_qa(user_id, question, answer, cited)
            return QAAnswer(text=answer, hits=hits, cited_ids=cited, used_llm=False)

        context = self._build_context(hits, max_chars=12000)
        messages = [
            {"role": "system", "content": QA_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"课程资料：\n{context}\n\n用户问题：{question}\n\n请给出带出处的回答。",
            },
        ]
        used_llm = True
        try:
            answer = self.llm.chat(messages, max_tokens=1400)
        except LLMError as exc:
            used_llm = False
            answer = self._fallback_answer(question, hits, reason=str(exc))
        answer = answer.strip()
        reference = self._references(hits)
        if reference and "参考课程" not in answer:
            answer = answer + "\n\n" + reference
        cited = [hit.course.id for hit in hits]
        self.db.log_qa(user_id, question, answer, cited)
        return QAAnswer(text=answer, hits=hits, cited_ids=cited, used_llm=used_llm)

    def _build_context(self, hits: List[SearchHit], max_chars: int) -> str:
        blocks: List[str] = []
        used = 0
        for index, hit in enumerate(hits, start=1):
            course = hit.course
            page_label = f" / P{course.page}" if course.page > 1 else ""
            outline = course.outline_text()
            block = (
                f"[课程 {index}]\n"
                f"标题：{course.title}\n"
                f"BV/分P：{course.bvid}{page_label}（知识库 ID：{course.id}）\n"
                f"UP 主：{course.uploader or '未知'}\n"
                f"来源：{course.transcript_source}，时长：{course.duration_sec} 秒\n"
                f"简介：{course.summary}\n"
                f"知识大纲：\n{outline or '（无）'}\n"
                f"相关片段：{hit.excerpt or '（无）'}\n"
            )
            if used + len(block) > max_chars:
                remaining = max_chars - used
                if remaining > 200:
                    blocks.append(block[:remaining])
                break
            blocks.append(block)
            used += len(block)
        return "\n".join(blocks)

    @staticmethod
    def _references(hits: List[SearchHit]) -> str:
        lines = ["参考课程："]
        for index, hit in enumerate(hits, start=1):
            course = hit.course
            page_label = f" / P{course.page}" if course.page > 1 else ""
            lines.append(f"{index}. 《{course.title}》 — {course.bvid}{page_label} — {course.source_url}")
        return "\n".join(lines)

    @staticmethod
    def _fallback_answer(question: str, hits: List[SearchHit], reason: str = "") -> str:
        lines = [
            "（当前大模型不可用，以下为本地检索结果，仍可依据知识库回答）",
            f"问题：{question}",
            "",
        ]
        for index, hit in enumerate(hits[:3], start=1):
            course = hit.course
            page_label = f" / P{course.page}" if course.page > 1 else ""
            lines.append(f"{index}. 《{course.title}》（{course.bvid}{page_label}）")
            if course.summary:
                lines.append(f"   简介：{course.summary[:180]}")
            if hit.excerpt:
                lines.append(f"   相关片段：{hit.excerpt[:220]}")
            lines.append("")
        if reason:
            lines.append("（检索正常；LLM 错误已脱敏记录，可稍后重试。）")
        return "\n".join(lines).strip()
