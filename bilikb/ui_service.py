"""UI 服务层（Facade）。

PySide6 只依赖本模块的数据类与方法；B 站解析、ASR、LLM、SQLite、DSH-IM
等业务逻辑全部复用现有模块，UI 不拼 SQL、不发 HTTP。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .bilibili import BilibiliClient, parse_bilibili_url
from .config import Config
from .db import Database
from .errors import BiliKBError, ConfigError, MissingCredentialError
from .exporter import export_course
from .llm import LLMClient
from .models import Course, SearchHit, TaskRecord
from .pipeline import IngestResult as CoreIngestResult
from .pipeline import IngestService as CoreIngestService
from .qa import QAService as CoreQAService
from .security import REDACTOR, get_env, load_credentials
from .summarize import Summarizer
from .tasks import Notifier, TaskQueue, Worker
from .utils import extract_query_terms, format_duration, now_iso
from .wechat import WeChatDelivery


SOURCE_LABELS = {
    "subtitle": "字幕",
    "paraformer": "Paraformer",
    "manual": "手动",
}
STATUS_LABELS = {
    "queued": "排队中",
    "running": "运行中",
    "succeeded": "成功",
    "failed": "失败",
    "canceled": "已取消",
}
SUBTITLE_LABELS = {
    "official": "官方字幕",
    "ai": "AI 字幕",
    "none": "无字幕（将走 ASR）",
    "login_required": "需登录 cookies",
    "unknown": "未知",
}


@dataclass
class PagePreview:
    page: int
    title: str
    duration_sec: int
    subtitle_status: str
    subtitle_label: str
    language: str = ""
    reason: str = ""


@dataclass
class ParseResult:
    bv: str
    title: str
    uploader: str
    duration_sec: int
    source_url: str
    pages: List[PagePreview] = field(default_factory=list)
    need_cookies: bool = False
    is_multi: bool = False

    @property
    def page_ids(self) -> List[int]:
        return [page.page for page in self.pages]


@dataclass
class CourseItem:
    id: str
    bvid: str
    page: int
    title: str
    uploader: str
    duration_sec: int
    source: str
    source_label: str
    updated_at: str
    created_at: str = ""
    url: str = ""

    @classmethod
    def from_course(cls, course: Course) -> "CourseItem":
        return cls(
            id=course.id,
            bvid=course.bvid,
            page=course.page,
            title=course.title,
            uploader=course.uploader,
            duration_sec=course.duration_sec,
            source=course.transcript_source,
            source_label=SOURCE_LABELS.get(course.transcript_source, course.transcript_source),
            updated_at=course.updated_at,
            created_at=course.created_at,
            url=course.source_url,
        )


@dataclass
class CourseDetail(CourseItem):
    summary: str = ""
    outline: List[Dict[str, Any]] = field(default_factory=list)
    outline_text: str = ""
    transcript_text: str = ""
    transcript_language: str = ""
    quality_notes: List[str] = field(default_factory=list)
    char_count: int = 0
    segment_count: int = 0
    part_title: str = ""


@dataclass
class CourseHit:
    course_id: str
    title: str
    bvid: str
    page: int
    source: str
    score: float
    matched_terms: List[str]
    excerpt: str
    url: str


@dataclass
class Citation:
    course_id: str
    title: str
    bvid: str
    page: int
    url: str
    source: str
    timestamps: List[str] = field(default_factory=list)


@dataclass
class QaAnswer:
    answer_text: str
    citations: List[Citation] = field(default_factory=list)
    fallback: bool = False
    elapsed_ms: int = 0
    cited_ids: List[str] = field(default_factory=list)


@dataclass
class QaRecord:
    id: str
    user_id: str
    question: str
    answer: str
    cited_ids: List[str]
    created_at: str


@dataclass
class TaskItem:
    id: str
    short_id: str
    source_url: str
    status: str
    status_label: str
    stage: str
    message: str
    error_code: str
    created_at: str
    updated_at: str
    mode: str = "队列"

    @classmethod
    def from_task(cls, task: TaskRecord, mode: str = "队列") -> "TaskItem":
        return cls(
            id=task.id,
            short_id=task.id[:8],
            source_url=task.source_url,
            status=task.status,
            status_label=STATUS_LABELS.get(task.status, task.status),
            stage=task.stage,
            message=task.message,
            error_code=task.error_code,
            created_at=task.created_at,
            updated_at=task.updated_at,
            mode=mode,
        )


@dataclass
class IngestResult:
    ok: bool
    courses: List[CourseItem] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    elapsed_ms: int = 0
    task_ids: List[str] = field(default_factory=list)
    queued: bool = False
    stopped: bool = False
    total_pages: int = 0
    success_count: int = 0
    fail_count: int = 0
    error_code: str = ""


class UiContext:
    """持有共享服务实例；不包含任何凭证值。"""

    def __init__(self, config: Config, logger=None):
        self.config = config
        self.logger = logger
        self.db = Database(config.app.db_path)
        self.db.init()
        self.bilibili = BilibiliClient(config)
        self.missing_credentials: List[str] = []
        self.credentials = None
        try:
            self.credentials = load_credentials(
                config.asr.api_key_env, config.asr.workspace_id_env
            )
        except MissingCredentialError as exc:
            self.missing_credentials = list(exc.names)
        self.llm: Optional[LLMClient] = None
        self.summarizer: Optional[Summarizer] = None
        self.asr = None
        self.pipeline: Optional[CoreIngestService] = None
        self.qa: Optional[CoreQAService] = None
        if self.credentials is not None:
            from .asr import ParaformerClient

            self.llm = LLMClient(config, self.credentials)
            self.summarizer = Summarizer(config, self.llm)
            self.asr = ParaformerClient(config, self.credentials)
            self.pipeline = CoreIngestService(
                config, self.db, self.bilibili, self.summarizer, asr=self.asr, logger=logger
            )
            self.qa = CoreQAService(config, self.db, self.llm)
        self.queue = TaskQueue(self.db, config)
        self.delivery = WeChatDelivery(config)
        self.notifier = Notifier(config, delivery=self.delivery, logger=logger)

    @property
    def has_credentials(self) -> bool:
        return self.credentials is not None


class EnvService:
    def __init__(self, context: UiContext):
        self.context = context

    def check(self) -> Dict[str, Any]:
        config = self.context.config
        names = (
            config.asr.api_key_env,
            config.asr.workspace_id_env,
            config.wechat.bot_id_env,
            config.wechat.target_id_env,
        )
        status = {name: bool(get_env(name)) for name in names}
        status.update(
            {
                "wechat_enabled": bool(config.wechat.enabled),
                "wechat_configured": bool(status[config.wechat.bot_id_env] and status[config.wechat.target_id_env]),
                "cookies_file": config.bilibili.cookies_file,
                "cookies_exists": bool(config.bilibili.cookies_file and Path(config.bilibili.cookies_file).exists()),
                "db_path": str(config.app.db_path),
                "config_path": str(config.path),
                "missing_credentials": list(self.context.missing_credentials),
                "service_ready": self.context.has_credentials,
            }
        )
        return status


class IngestService:
    def __init__(self, context: UiContext):
        self.context = context
        self._stop_event = threading.Event()

    def parse(self, url: str, progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None) -> ParseResult:
        config = self.context.config
        ref = parse_bilibili_url(url, session=self.context.bilibili.session)
        meta = self.context.bilibili.fetch_meta(ref)
        pages: List[PagePreview] = []
        need_cookies = False
        total = len(meta.pages)
        for index, page in enumerate(meta.pages, start=1):
            if progress_cb:
                progress_cb(
                    {
                        "stage": "probe_subtitle",
                        "message": f"检测字幕 P{page.page}/{total}",
                        "current_page": page.page,
                        "total_pages": total,
                    }
                )
            try:
                probe = self.context.bilibili.probe_subtitle(meta, page)
                status, language, reason = probe.status, probe.language, probe.reason
            except BiliKBError as exc:
                status, language, reason = "unknown", "", REDACTOR.redact(str(exc))
            except Exception as exc:  # pragma: no cover - 防御
                status, language, reason = "unknown", "", REDACTOR.redact(str(exc))
            if status == "login_required":
                need_cookies = True
            pages.append(
                PagePreview(
                    page=page.page,
                    title=page.part or f"P{page.page}",
                    duration_sec=page.duration,
                    subtitle_status=status,
                    subtitle_label=SUBTITLE_LABELS.get(status, status),
                    language=language,
                    reason=reason,
                )
            )
        return ParseResult(
            bv=meta.bvid,
            title=meta.title,
            uploader=meta.uploader,
            duration_sec=meta.duration,
            source_url=ref.source_url,
            pages=pages,
            need_cookies=need_cookies,
            is_multi=len(meta.pages) > 1,
        )

    def start(
        self,
        url: str,
        page_ids: Optional[Sequence[int]],
        mode: str,
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> IngestResult:
        self._stop_event.clear()
        selected = [int(page) for page in (page_ids or [])]
        total_pages = len(selected)
        started = time.monotonic()
        if mode == "queue":
            ref = parse_bilibili_url(url, session=self.context.bilibili.session)
            task_ids: List[str] = []
            if selected:
                base_url = f"https://www.bilibili.com/video/{ref.key}"
                for page in selected:
                    # 即使只选 P1 也显式带 ?p=1，避免 worker 把它当成“未指定 p”处理全部分 P。
                    task = self.context.queue.enqueue(f"{base_url}?p={page}")
                    task_ids.append(task.id)
            else:
                task = self.context.queue.enqueue(url)
                task_ids.append(task.id)
            return IngestResult(
                ok=True,
                queued=True,
                task_ids=task_ids,
                total_pages=total_pages,
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )

        if self.context.pipeline is None:
            raise MissingCredentialError(self.context.missing_credentials)

        current_page = []
        total = total_pages

        def pipeline_progress(stage: str, message: str) -> None:
            message = REDACTOR.redact(message)
            match = re.search(r"P(\d+)", message)
            if match:
                current_page[:] = [int(match.group(1))]
            if progress_cb:
                progress_cb(
                    {
                        "stage": stage,
                        "message": message,
                        "current_page": current_page[0] if current_page else 0,
                        "total_pages": total,
                        "percent": None,
                    }
                )

        try:
            core = self.context.pipeline.ingest_url(
                url,
                pages=selected or None,
                progress=pipeline_progress,
                stop_event=self._stop_event,
            )
        except BiliKBError as exc:
            return IngestResult(
                ok=False,
                errors=[REDACTOR.redact(str(exc))],
                elapsed_ms=int((time.monotonic() - started) * 1000),
                total_pages=total,
                fail_count=1,
                error_code=exc.code,
            )
        courses = [CourseItem.from_course(course) for course in core.courses]
        return IngestResult(
            ok=bool(courses) and not core.errors,
            courses=courses,
            errors=[REDACTOR.redact(item) for item in core.errors],
            notes=[REDACTOR.redact(item) for item in core.notes],
            elapsed_ms=int((time.monotonic() - started) * 1000),
            stopped=core.stopped,
            total_pages=total,
            success_count=len(courses),
            fail_count=len(core.errors),
        )

    def stop_waiting(self) -> None:
        self._stop_event.set()


class CourseService:
    def __init__(self, context: UiContext):
        self.context = context
        self.db = context.db

    def list(
        self,
        query: str = "",
        source: str = "all",
        sort: str = "created_desc",
        page: int = 1,
        page_size: int = 50,
    ) -> Tuple[List[CourseItem], int]:
        page = max(1, int(page))
        page_size = max(1, int(page_size))
        courses, total = self.db.query_courses(
            query=query,
            source=source,
            sort=sort,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
        return [CourseItem.from_course(course) for course in courses], total

    def detail(self, course_id: str) -> Optional[CourseDetail]:
        course = self.db.get_course(course_id)
        if not course:
            return None
        import json

        try:
            segments = json.loads(course.transcript_segments_json or "[]")
        except (TypeError, ValueError):
            segments = []
        return CourseDetail(
            **CourseItem.from_course(course).__dict__,
            summary=course.summary,
            outline=course.outline,
            outline_text=course.outline_text(),
            transcript_text=course.transcript_text,
            transcript_language=course.transcript_language,
            quality_notes=course.notes,
            char_count=len(course.transcript_text),
            segment_count=len(segments),
            part_title=course.part_title,
        )

    def search(self, query: str, top_k: int = 5) -> List[CourseHit]:
        hits = self.db.search_courses(query, top_k=top_k)
        return [
            CourseHit(
                course_id=hit.course.id,
                title=hit.course.title,
                bvid=hit.course.bvid,
                page=hit.course.page,
                source=hit.course.transcript_source,
                score=hit.score,
                matched_terms=hit.matched_terms,
                excerpt=hit.excerpt,
                url=hit.course.source_url,
            )
            for hit in hits
        ]

    def export(self, course_id: str) -> str:
        course = self.db.get_course(course_id)
        if not course:
            raise BiliKBError(f"找不到课程：{course_id}")
        output = export_course(course, Path(self.context.config.app.data_dir) / "exports")
        return str(output)

    def delete(self, course_id: str) -> bool:
        return self.db.delete_course(course_id)

    def stats(self) -> Dict[str, Any]:
        stats = self.db.stats()
        stats["subtitle_courses"] = self.db.count_courses("subtitle")
        stats["paraformer_courses"] = self.db.count_courses("paraformer")
        return stats

    def recent(self, limit: int = 10) -> List[CourseItem]:
        return [CourseItem.from_course(course) for course in self.db.list_courses(limit=limit)]


class QaService:
    def __init__(self, context: UiContext):
        self.context = context
        self.db = context.db

    def ask(self, question: str, user_id: str = "pc", use_llm: bool = True) -> QaAnswer:
        started = time.monotonic()
        if self.context.qa is not None:
            core = self.context.qa.answer(question, user_id=user_id, use_llm=use_llm)
        else:
            core = self._local_answer(question, user_id)
        timestamps = _extract_timestamps(core.text)
        citations = [
            Citation(
                course_id=hit.course.id,
                title=hit.course.title,
                bvid=hit.course.bvid,
                page=hit.course.page,
                url=hit.course.source_url,
                source=hit.course.transcript_source,
                timestamps=timestamps[:6],
            )
            for hit in core.hits
        ]
        return QaAnswer(
            answer_text=core.text,
            citations=citations,
            fallback=not core.used_llm,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            cited_ids=core.cited_ids,
        )

    def _local_answer(self, question: str, user_id: str):
        from .qa import QAAnswer

        hits = self.db.search_courses(question, top_k=self.context.config.llm.qa_top_k)
        if not hits:
            text = (
                f"知识库里还没有找到与「{question}」相关的课程。\n"
                "你可以先在入库页添加 B 站课程链接。"
            )
            self.db.log_qa(user_id, question, text, [])
            return QAAnswer(text=text, hits=[], cited_ids=[], used_llm=False)
        lines = ["（当前仅本地检索，未调用 LLM）", f"问题：{question}", ""]
        for index, hit in enumerate(hits[:3], start=1):
            course = hit.course
            page_label = f" / P{course.page}" if course.page > 1 else ""
            lines.append(f"{index}. 《{course.title}》（{course.bvid}{page_label}）")
            if hit.excerpt:
                lines.append(f"   相关片段：{hit.excerpt}")
        text = "\n".join(lines)
        cited = [hit.course.id for hit in hits]
        self.db.log_qa(user_id, question, text, cited)
        return QAAnswer(text=text, hits=hits, cited_ids=cited, used_llm=False)

    def history(self, limit: int = 50) -> List[QaRecord]:
        import json

        records = []
        for row in self.db.recent_qa(limit):
            try:
                cited = json.loads(row.get("cited_course_ids") or "[]")
            except (TypeError, ValueError):
                cited = []
            records.append(
                QaRecord(
                    id=row.get("id", ""),
                    user_id=row.get("user_id", ""),
                    question=row.get("question", ""),
                    answer=row.get("answer", ""),
                    cited_ids=cited if isinstance(cited, list) else [],
                    created_at=row.get("created_at", ""),
                )
            )
        return records


class TaskService:
    def __init__(self, context: UiContext):
        self.context = context
        self.db = context.db

    def list(self, status: str = "all", page: int = 1, page_size: int = 50) -> Tuple[List[TaskItem], int]:
        page = max(1, int(page))
        page_size = max(1, int(page_size))
        tasks = self.db.list_tasks(status=status, limit=page_size, offset=(page - 1) * page_size)
        total = self.db.count_tasks(status=status)
        return [TaskItem.from_task(task) for task in tasks], total

    def recent(self, limit: int = 10) -> List[TaskItem]:
        return [TaskItem.from_task(task) for task in self.db.list_tasks(limit=limit)]

    def retry(self, task_id: str) -> str:
        task = self.db.get_task(task_id)
        if not task:
            raise BiliKBError(f"找不到任务：{task_id}")
        return self.context.queue.enqueue(task.source_url).id

    def cancel(self, task_id: str) -> bool:
        task = self.db.get_task(task_id)
        if not task or task.status != "queued":
            return False
        self.db.update_task(task_id, status="canceled", stage="canceled", message="用户取消")
        return True

    def run_worker_once(self) -> Dict[str, Any]:
        if self.context.pipeline is None:
            raise MissingCredentialError(self.context.missing_credentials)
        worker = Worker(self.context.config, self.db, self.context.pipeline, self.context.notifier)
        worked = worker.run_once()
        return {"worked": worked}


class SettingsService:
    def __init__(self, context: UiContext):
        self.context = context
        self.config = context.config

    def get_config_text(self) -> str:
        return self.config.path.read_text(encoding="utf-8-sig")

    def save_config_text(self, text: str) -> Dict[str, Any]:
        temp = self.config.path.with_name(self.config.path.name + ".ui-tmp")
        try:
            temp.write_text(text, encoding="utf-8")
            from .config import load_config

            load_config(temp)
            os.replace(str(temp), str(self.config.path))
            return {"ok": True, "error": "", "path": str(self.config.path)}
        except (ConfigError, OSError, ValueError) as exc:
            return {"ok": False, "error": REDACTOR.redact(str(exc)), "path": str(self.config.path)}
        finally:
            try:
                if temp.exists():
                    temp.unlink()
            except OSError:
                pass

    def restore_default(self) -> Dict[str, Any]:
        example = self.config.root / "config.example.yaml"
        if not example.exists():
            return {"ok": False, "error": "找不到 config.example.yaml"}
        return self.save_config_text(example.read_text(encoding="utf-8"))

    def paths(self) -> Dict[str, str]:
        config = self.config
        return {
            "项目目录": str(config.root),
            "配置文件": str(config.path),
            "数据库": str(config.app.db_path),
            "音频目录": str(config.bilibili.audio_download_dir),
            "导出目录": str(Path(config.app.data_dir) / "exports"),
            "日志目录": str(config.app.log_dir),
        }

    def security_scan(self) -> Dict[str, Any]:
        script = self.config.root / "scripts" / "security_scan.py"
        if not script.exists():
            return {"ok": False, "output": "找不到 scripts/security_scan.py"}
        try:
            proc = subprocess.run(
                [sys.executable, str(script), "--include-tests"],
                cwd=str(self.config.root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            output = (proc.stdout or "") + (proc.stderr or "")
            return {"ok": proc.returncode == 0, "output": REDACTOR.redact(output)}
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "output": REDACTOR.redact(f"安全扫描失败：{exc}")}

    def env_check(self) -> Dict[str, Any]:
        env = EnvService(self.context).check()
        return env

    def clear_audio(self) -> Dict[str, Any]:
        directory = Path(self.config.bilibili.audio_download_dir)
        deleted = 0
        freed = 0
        if directory.exists():
            for path in directory.rglob("*"):
                if path.is_file():
                    try:
                        freed += path.stat().st_size
                        path.unlink()
                        deleted += 1
                    except OSError:
                        continue
        return {"deleted": deleted, "freed_bytes": freed}

    def rebuild_fts(self) -> int:
        return self.context.db.rebuild_fts()

    def database_stats(self) -> Dict[str, Any]:
        return self.context.db.stats()


class WechatService:
    def __init__(self, context: UiContext):
        self.context = context

    def test(self, text: str) -> Dict[str, Any]:
        result = self.context.delivery.send_long(text)
        return {
            "sent": result.sent,
            "code": result.code,
            "message": result.message,
            "segments": result.segments,
        }

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.context.config.wechat.enabled,
            "configured": self.context.delivery.configured,
            "description": self.context.delivery.describe(),
            "base_url": self.context.delivery.base_url,
        }


class UiServices:
    """UI 的唯一入口，聚合所有 Service。"""

    def __init__(self, config: Config, logger=None):
        self.config = config
        self.logger = logger
        self.context = UiContext(config, logger=logger)
        self.env = EnvService(self.context)
        self.ingest = IngestService(self.context)
        self.courses = CourseService(self.context)
        self.qa = QaService(self.context)
        self.tasks = TaskService(self.context)
        self.settings = SettingsService(self.context)
        self.wechat = WechatService(self.context)


def _extract_timestamps(text: str) -> List[str]:
    values = re.findall(r"\[\d{1,2}:\d{2}(?::\d{2})?\]", text or "")
    seen = []
    for value in values:
        if value not in seen:
            seen.append(value)
    return seen
