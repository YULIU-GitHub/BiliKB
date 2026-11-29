"""课程处理流水线：M1 → (M2) → M3 → M4。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from .bilibili import BilibiliClient, BilibiliRef, parse_bilibili_url
from .config import Config
from .db import Database
from .errors import BiliKBError, SubtitleError
from .models import Course, PageInfo, Transcript, VideoMeta
from .security import REDACTOR
from .summarize import Summarizer
from .utils import extract_query_terms, format_duration, json_dumps, now_iso

ProgressCallback = Callable[[str, str], None]


@dataclass
class IngestResult:
    ref: BilibiliRef
    meta: VideoMeta
    courses: List[Course] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    stopped: bool = False

    @property
    def ok(self) -> bool:
        return bool(self.courses) and not self.errors

    @property
    def partial(self) -> bool:
        return bool(self.courses) and bool(self.errors)


class IngestService:
    def __init__(
        self,
        config: Config,
        db: Database,
        bilibili: BilibiliClient,
        summarizer: Summarizer,
        asr=None,
        logger=None,
    ):
        self.config = config
        self.db = db
        self.bilibili = bilibili
        self.summarizer = summarizer
        self.asr = asr
        self.logger = logger

    def _log(self, level: str, message: str) -> None:
        if self.logger:
            getattr(self.logger, level)(REDACTOR.redact(message))

    def ingest_url(
        self,
        url: str,
        *,
        page: Optional[int] = None,
        pages: Optional[Sequence[int]] = None,
        task_id: str = "",
        progress: Optional[ProgressCallback] = None,
        stop_event=None,
    ) -> IngestResult:
        def report(stage: str, message: str) -> None:
            if progress:
                try:
                    progress(stage, message)
                except Exception:
                    pass
            self._log("info", f"[{stage}] {message}")

        report("parse", "解析 B 站链接")
        ref = parse_bilibili_url(url, session=self.bilibili.session)
        if page:
            ref.page = int(page)
            ref.explicit_page = True
        report("meta", "获取视频元数据")
        meta = self.bilibili.fetch_meta(ref)
        selected_pages, select_note = self.bilibili.select_pages(meta, ref)
        if pages:
            requested = []
            for page_number in pages:
                found = meta.page(int(page_number))
                if not found:
                    raise BiliKBError(f"找不到分 P：P{page_number}")
                requested.append(found)
            selected_pages = requested
        result = IngestResult(ref=ref, meta=meta)
        if select_note:
            result.notes.append(select_note)
            report("meta", select_note)

        for page_info in selected_pages:
            if stop_event is not None and stop_event.is_set():
                result.stopped = True
                result.notes.append("已停止等待：后续分 P 未处理")
                report("stopped", "已停止等待，后续分 P 未处理")
                break
            try:
                course = self._ingest_page(ref, meta, page_info, report)
                result.courses.append(course)
                report("done", f"已入库：{course.title}")
            except BiliKBError as exc:
                message = REDACTOR.redact(str(exc))
                result.errors.append(f"P{page_info.page}：{message}")
                self._log("warning", f"P{page_info.page} 处理失败：{message}")
            except Exception as exc:  # pragma: no cover - 防御
                message = REDACTOR.redact(f"未预期错误：{exc}")
                result.errors.append(f"P{page_info.page}：{message}")
                self._log("exception", f"P{page_info.page} 处理异常：{message}")

        if not result.courses and result.errors:
            # 全部失败：把首个错误抛给任务层，便于记录 error_code。
            raise BiliKBError(result.errors[0], code="ingest-failed")
        return result

    def _ingest_page(
        self,
        ref: BilibiliRef,
        meta: VideoMeta,
        page: PageInfo,
        report: ProgressCallback,
    ) -> Course:
        title = meta.title
        if len(meta.pages) > 1:
            title = f"{meta.title}｜P{page.page} {page.part}".strip()
        report("subtitle", f"检查字幕：P{page.page}")
        transcript = self._transcript_for(meta, page, report)

        report("summary", "生成课程简介与知识大纲")
        summary = self.summarizer.summarize(meta, page, transcript)

        notes = list(summary.quality_notes)
        for note in transcript.quality_notes:
            if note not in notes:
                notes.append(note)
        now = now_iso()
        base_id = meta.bvid or (f"av{meta.aid}" if meta.aid else ref.key)
        course_id = base_id if page.page <= 1 else f"{base_id}_p{page.page}"
        course = Course(
            id=course_id,
            bvid=meta.bvid,
            page=page.page,
            part_title=page.part,
            title=title,
            uploader=meta.uploader,
            duration_sec=page.duration or meta.duration,
            source_url=ref.page_url(page.page),
            transcript_source=transcript.source,
            transcript_language=transcript.language,
            transcript_text=transcript.text,
            transcript_segments_json=transcript.segments_json(),
            summary=summary.summary,
            outline_json=summary.outline_json(),
            quality_notes=json_dumps(notes),
            created_at=now,
            updated_at=now,
        )
        self.db.upsert_course(course)
        return course

    def _transcript_for(self, meta: VideoMeta, page: PageInfo, report: ProgressCallback) -> Transcript:
        subtitle_result = self.bilibili.fetch_subtitles(meta, page)
        if subtitle_result.found:
            transcript = subtitle_result.transcript
            duration = max(1, int(page.duration or meta.duration or 0))
            min_chars = max(40, int(duration * float(self.config.bilibili.min_subtitle_chars_per_sec)))
            max_chars = int(duration * float(self.config.bilibili.max_subtitle_chars_per_sec))
            title_terms = extract_query_terms(meta.title)
            title_mismatch = bool(title_terms) and not any(
                term.lower() in transcript.text.lower() for term in title_terms
            )
            if title_mismatch:
                reason = "字幕内容与课程标题不匹配，疑似字幕错配"
                report("subtitle", reason + "；回退到音频转写")
            elif duration >= 120 and len(transcript.text) < min_chars:
                reason = (
                    f"字幕过短（{len(transcript.text)} 字 / {duration} 秒，低于质量阈值），"
                    "疑似字幕缺失或错配"
                )
                report("subtitle", reason + "；回退到音频转写")
            elif duration >= 60 and max_chars > 0 and len(transcript.text) > max_chars:
                reason = (
                    f"字幕过长（{len(transcript.text)} 字 / {duration} 秒，超过质量阈值），"
                    "疑似字幕错配"
                )
                report("subtitle", reason + "；回退到音频转写")
            else:
                report("subtitle", f"使用字幕（{transcript.language or '未知语言'}）")
                return transcript
        else:
            reason = subtitle_result.reason or "未找到字幕"
        report("subtitle", reason + "；回退到音频转写")
        if self.asr is None:
            raise SubtitleError(f"没有字幕且未配置转写客户端：{reason}")

        audio_dir = self.config.bilibili.audio_download_dir or self.config.asr.audio_download_dir
        report("audio", "下载音频")
        audio = self.bilibili.download_audio(meta, page, Path(audio_dir))
        report("asr", f"上传音频并提交 Paraformer（{round(audio.size_bytes / 1024 / 1024, 1)} MB）")
        transcript = self.asr.transcribe(audio.path)
        transcript.quality_notes.append(f"字幕不可用（{reason[:80]}），已使用音频转写")
        report("asr", f"转写完成：{len(transcript.text)} 字")
        return transcript


def format_ingest_summary(result: IngestResult) -> str:
    lines: List[str] = []
    lines.append(f"《{result.meta.title}》处理完成：{len(result.courses)} 个分 P 已入库。")
    for course in result.courses[:5]:
        lines.append(f"\n■ {course.title}")
        lines.append(f"  {course.bvid}" + (f" / P{course.page}" if course.page > 1 else ""))
        lines.append(f"  时长：{format_duration(course.duration_sec)}｜文本来源：{course.transcript_source}")
        lines.append(f"  简介：{course.summary[:160]}")
    if len(result.courses) > 5:
        lines.append(f"\n（其余 {len(result.courses) - 5} 个分 P 已入库，可用 list 查看）")
    if result.errors:
        lines.append("\n部分失败：")
        lines.extend(f"- {item}" for item in result.errors)
    for note in result.notes:
        lines.append(f"\n提示：{note}")
    return "\n".join(lines)
