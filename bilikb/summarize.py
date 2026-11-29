"""M3：课程简介 + 知识大纲生成。"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .errors import SummaryError
from .llm import LLMClient
from .models import CourseSummary, OutlineChapter, OutlinePoint, PageInfo, Transcript, VideoMeta
from .utils import clamp_summary, format_duration, format_timestamp

SYSTEM_PROMPT = """你是“哔知库”的课程知识整理助手。你的任务是把 B 站课程的字幕/转写文本整理成结构化的课程简介与知识大纲。
硬性要求：
1. 只依据用户提供的文本，不引入文本之外的知识、事实或课程信息。
2. 课程简介 200-400 字，必须包含：课程主题、目标受众、核心收获、适合谁学、前置知识要求（如无则写“无特殊要求”）。
3. 知识大纲按“一级章节 → 二级知识点”组织。每个知识点附 1-2 句要点说明。
4. 尽量保留时间戳（形如 00:12）或分 P 标记，方便回看；文本中没有时间信息时留空字符串。
5. 如果文本缺失、明显不完整，在 quality_notes 中标注“字幕缺失”或“转写不完整”。
6. 只输出一个 JSON 对象，不要 Markdown 代码块，不要额外解释。"""


class Summarizer:
    def __init__(self, config, llm: LLMClient):
        self.config = config
        self.llm = llm

    def build_messages(
        self,
        meta: VideoMeta,
        page: PageInfo,
        transcript: Transcript,
    ) -> List[Dict[str, str]]:
        text = transcript.timestamped_text or transcript.text
        truncated = False
        if len(text) > self.config.llm.max_input_chars:
            text = text[: self.config.llm.max_input_chars]
            truncated = True
        source_label = {"subtitle": "B 站字幕", "paraformer": "Paraformer 转写", "manual": "手动文本"}.get(
            transcript.source, transcript.source
        )
        page_label = f"P{page.page} {page.part}" if len(meta.pages) > 1 else "单 P"
        header = (
            f"课程标题：{meta.title}\n"
            f"UP 主：{meta.uploader or '未知'}\n"
            f"总时长：{format_duration(meta.duration)}\n"
            f"分 P：{page_label}\n"
            f"文本来源：{source_label}（语言：{transcript.language or '未知'}，字数：{len(transcript.text)}）\n"
        )
        if truncated:
            header += f"注意：文本超过 {self.config.llm.max_input_chars} 字，已截断，请在 quality_notes 标注“转写不完整”。\n"
        if transcript.quality_notes:
            header += "已知质量问题：" + "、".join(transcript.quality_notes) + "\n"
        user = (
            header
            + "\n请生成 JSON，结构如下：\n"
            + '{"summary":"课程简介","outline":[{"chapter":"章节名","start":"00:00","points":['
            + '{"title":"知识点","detail":"1-2 句要点","start":"00:00"}]}],"quality_notes":[]}\n\n'
            + "课程文本：\n"
            + text
        )
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ]

    def summarize(self, meta: VideoMeta, page: PageInfo, transcript: Transcript) -> CourseSummary:
        if not (transcript.text or "").strip():
            raise SummaryError("没有可总结的文本（字幕/转写为空），已跳过入库")
        messages = self.build_messages(meta, page, transcript)
        try:
            payload = self.llm.chat_json(messages, max_tokens=2600)
        except Exception as exc:
            raise SummaryError(f"生成课程总结失败：{exc}")

        summary_text = self._pick(payload, "summary", "course_summary", "introduction", "简介")
        if not summary_text:
            raise SummaryError("模型返回的 JSON 缺少 summary 字段")
        summary_text = clamp_summary(summary_text, self.config.llm.summary_max_chars)

        raw_outline = self._pick(payload, "outline", "chapters", "knowledge_outline", "大纲")
        outline = self._normalize_outline(raw_outline, self.config.llm.outline_max_depth)
        if not outline:
            raise SummaryError("模型返回的 JSON 缺少可用的知识大纲")

        notes: List[str] = []
        raw_notes = self._pick(payload, "quality_notes", "notes", "quality")
        if isinstance(raw_notes, str) and raw_notes.strip():
            notes.append(raw_notes.strip())
        elif isinstance(raw_notes, list):
            notes.extend(str(item) for item in raw_notes if str(item).strip())
        for note in transcript.quality_notes:
            if note and note not in notes:
                notes.append(note)
        if len(transcript.text) > self.config.llm.max_input_chars and "转写不完整" not in notes:
            notes.append("转写不完整")

        return CourseSummary(
            summary=summary_text,
            outline=outline,
            quality_notes=notes,
            raw_json="",
            model=self.config.llm.model,
        )

    @staticmethod
    def _pick(payload: Dict[str, Any], *keys: str) -> Any:
        for key in keys:
            if key in payload and payload[key] not in (None, ""):
                return payload[key]
        return None

    def _normalize_outline(self, raw: Any, max_depth: int) -> List[OutlineChapter]:
        if isinstance(raw, dict):
            raw = raw.get("chapters") or raw.get("outline") or []
        if not isinstance(raw, list):
            return []

        chapters: List[OutlineChapter] = []
        for item in raw:
            if isinstance(item, str):
                chapter = OutlineChapter(chapter=item.strip())
                if chapter.chapter:
                    chapters.append(chapter)
                continue
            if not isinstance(item, dict):
                continue
            chapter_name = str(
                item.get("chapter") or item.get("title") or item.get("name") or item.get("section") or ""
            ).strip()
            chapter_start = self._normalize_time(item.get("start") or item.get("timestamp") or item.get("time"))
            raw_points = item.get("points") or item.get("knowledge_points") or item.get("items") or item.get("children")
            points: List[OutlinePoint] = []
            if isinstance(raw_points, list):
                for point in raw_points:
                    if isinstance(point, str):
                        if point.strip():
                            points.append(OutlinePoint(title=point.strip()))
                        continue
                    if not isinstance(point, dict):
                        continue
                    title = str(
                        point.get("title") or point.get("name") or point.get("point") or point.get("knowledge_point") or ""
                    ).strip()
                    detail = str(
                        point.get("detail") or point.get("description") or point.get("summary") or point.get("content") or ""
                    ).strip()
                    start = self._normalize_time(
                        point.get("start") or point.get("timestamp") or point.get("time")
                    )
                    if title or detail:
                        points.append(OutlinePoint(title=title or detail[:30], detail=detail, start=start))
            if not chapter_name and points:
                chapter_name = "课程内容"
            if chapter_name:
                chapters.append(OutlineChapter(chapter=chapter_name, points=points, start=chapter_start))
        if max_depth <= 1:
            # 只保留一级：有二级知识点时，把知识点压平成一级章节。
            flattened: List[OutlineChapter] = []
            for chapter in chapters:
                if not chapter.points:
                    flattened.append(chapter)
                    continue
                for point in chapter.points:
                    flattened.append(OutlineChapter(chapter=point.title, start=point.start, points=[]))
            return flattened
        return chapters

    @staticmethod
    def _normalize_time(value: Any) -> str:
        if value is None or value == "":
            return ""
        if isinstance(value, (int, float)):
            return format_timestamp(value)
        text = str(value).strip()
        if not text:
            return ""
        match = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", text)
        if match:
            first, second, third = match.groups()
            if third is not None:
                return f"{int(first):02d}:{int(second):02d}:{int(third):02d}"
            return f"{int(first):02d}:{int(second):02d}"
        if re.match(r"^\d+(\.\d+)?$", text):
            return format_timestamp(float(text))
        # 去掉中文“分/秒”描述，保留原始文本。
        return text[:20]


def outline_to_text(outline: List[OutlineChapter]) -> str:
    lines: List[str] = []
    for chapter in outline:
        prefix = f"[{chapter.start}] " if chapter.start else ""
        lines.append(f"{prefix}{chapter.chapter}")
        for point in chapter.points:
            p_prefix = f"[{point.start}] " if point.start else ""
            line = f"  - {p_prefix}{point.title}"
            if point.detail:
                line += f"：{point.detail}"
            lines.append(line)
    return "\n".join(lines)
