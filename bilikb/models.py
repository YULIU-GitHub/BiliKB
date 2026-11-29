"""数据模型：课程、转写、总结、任务与检索结果。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


def _format_ts(seconds: float) -> str:
    try:
        total = int(max(0, float(seconds)))
    except (TypeError, ValueError):
        return "00:00"
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


@dataclass
class PageInfo:
    page: int
    cid: int
    part: str = ""
    duration: int = 0


@dataclass
class VideoMeta:
    bvid: str
    aid: Optional[int]
    title: str
    uploader: str
    duration: int
    source_url: str
    pages: List[PageInfo] = field(default_factory=list)
    cover: str = ""
    pubdate: Optional[int] = None
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    def page(self, number: int) -> Optional[PageInfo]:
        for item in self.pages:
            if item.page == number:
                return item
        return None

    @property
    def is_multi_page(self) -> bool:
        return len(self.pages) > 1


@dataclass
class TranscriptSegment:
    start: float
    end: float
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {"start": round(float(self.start), 3), "end": round(float(self.end), 3), "text": self.text}


@dataclass
class Transcript:
    text: str
    segments: List[TranscriptSegment] = field(default_factory=list)
    source: str = "manual"  # subtitle | paraformer | manual
    language: str = ""
    quality_notes: List[str] = field(default_factory=list)
    raw_format: str = ""
    task_id: str = ""

    @property
    def timestamped_text(self) -> str:
        """带 [MM:SS] 时间戳的文本，用于 LLM 提示词与展示。"""
        if not self.segments:
            return self.text
        lines = []
        for seg in self.segments:
            text = (seg.text or "").strip()
            if not text:
                continue
            lines.append(f"[{_format_ts(seg.start)}] {text}")
        return "\n".join(lines) if lines else self.text

    @property
    def char_count(self) -> int:
        return len(self.text or "")

    def segments_json(self) -> str:
        return json.dumps([s.to_dict() for s in self.segments], ensure_ascii=False)


@dataclass
class OutlinePoint:
    title: str
    detail: str = ""
    start: str = ""

    def to_dict(self) -> Dict[str, str]:
        data = {"title": self.title, "detail": self.detail}
        if self.start:
            data["start"] = self.start
        return data


@dataclass
class OutlineChapter:
    chapter: str
    points: List[OutlinePoint] = field(default_factory=list)
    start: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"chapter": self.chapter, "points": [p.to_dict() for p in self.points]}
        if self.start:
            data["start"] = self.start
        return data


@dataclass
class CourseSummary:
    summary: str
    outline: List[OutlineChapter] = field(default_factory=list)
    quality_notes: List[str] = field(default_factory=list)
    raw_json: str = ""
    model: str = ""

    def outline_json(self) -> str:
        return json.dumps([c.to_dict() for c in self.outline], ensure_ascii=False)

    def outline_text(self) -> str:
        lines = []
        for chapter in self.outline:
            prefix = f"[{chapter.start}] " if chapter.start else ""
            lines.append(f"{prefix}{chapter.chapter}")
            for point in chapter.points:
                p_prefix = f"[{point.start}] " if point.start else ""
                line = f"  - {p_prefix}{point.title}"
                if point.detail:
                    line += f"：{point.detail}"
                lines.append(line)
        return "\n".join(lines)


@dataclass
class Course:
    id: str
    bvid: str
    page: int
    title: str
    uploader: str
    duration_sec: int
    source_url: str
    transcript_source: str
    transcript_text: str
    summary: str
    outline_json: str
    created_at: str
    updated_at: str
    part_title: str = ""
    transcript_language: str = ""
    transcript_segments_json: str = "[]"
    quality_notes: str = "[]"

    @property
    def outline(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads(self.outline_json or "[]")
            return data if isinstance(data, list) else []
        except (TypeError, ValueError):
            return []

    @property
    def notes(self) -> List[str]:
        try:
            data = json.loads(self.quality_notes or "[]")
            return [str(x) for x in data] if isinstance(data, list) else []
        except (TypeError, ValueError):
            return []

    def outline_text(self) -> str:
        lines: List[str] = []
        for chapter in self.outline:
            if not isinstance(chapter, dict):
                continue
            start = chapter.get("start") or ""
            name = chapter.get("chapter") or chapter.get("title") or ""
            lines.append((f"[{start}] " if start else "") + str(name))
            for point in chapter.get("points") or []:
                if not isinstance(point, dict):
                    continue
                p_start = point.get("start") or ""
                p_title = point.get("title") or ""
                p_detail = point.get("detail") or ""
                line = "  - " + (f"[{p_start}] " if p_start else "") + str(p_title)
                if p_detail:
                    line += f"：{p_detail}"
                lines.append(line)
        return "\n".join(lines)

    def to_dict(self, include_transcript: bool = False) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "id": self.id,
            "bvid": self.bvid,
            "page": self.page,
            "part_title": self.part_title,
            "title": self.title,
            "uploader": self.uploader,
            "duration_sec": self.duration_sec,
            "source_url": self.source_url,
            "transcript_source": self.transcript_source,
            "transcript_language": self.transcript_language,
            "summary": self.summary,
            "outline": self.outline,
            "quality_notes": self.notes,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        if include_transcript:
            data["transcript_text"] = self.transcript_text
            data["transcript_segments_json"] = self.transcript_segments_json
        return data


@dataclass
class SearchHit:
    course: Course
    score: float
    matched_terms: List[str] = field(default_factory=list)
    excerpt: str = ""


@dataclass
class TaskRecord:
    id: str
    kind: str
    source_url: str
    status: str
    stage: str
    message: str
    error_code: str
    course_id: str
    created_at: str
    updated_at: str

    @property
    def is_finished(self) -> bool:
        return self.status in ("succeeded", "failed")


@dataclass
class AgentReply:
    text: str
    kind: str  # ingest | qa | status | list | error
    course_ids: List[str] = field(default_factory=list)
    task_id: str = ""
    used_llm: bool = False


@dataclass
class SubtitleResult:
    transcript: Optional[Transcript] = None
    reason: str = ""
    login_required: bool = False

    @property
    def found(self) -> bool:
        return self.transcript is not None and bool((self.transcript.text or "").strip())


@dataclass
class SubtitleProbe:
    status: str  # official | ai | none | login_required
    language: str = ""
    reason: str = ""
