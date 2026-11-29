"""PC / 微信共享入口：意图识别 → 入库 / 状态 / 课程列表 / 问答。"""

from __future__ import annotations

import re
from typing import List, Optional

from .bilibili import extract_bilibili_url
from .config import Config
from .db import Database
from .errors import BiliKBError
from .models import AgentReply, Course, TaskRecord
from .pipeline import IngestService, format_ingest_summary
from .qa import QAService
from .security import REDACTOR
from .tasks import TaskQueue, format_task_list
from .utils import format_duration

_STATUS_RE = re.compile(
    r"(任务状态|处理状态|转写状态|当前状态|什么状态|进度|任务队列|队列|还要多久|到哪了|完成了吗|好了吗|转写好了|处理好了|入库了吗)"
)
_LIST_RE = re.compile(r"(我学过什么|我学过哪些|课程列表|有哪些课程|入库了哪些|知识库.*(有|包括)|列出.*课程|全部课程)")
_QA_HINT_RE = re.compile(r"(关于|相关|内容|讲了|什么是|是什么|如何|怎么|为什么|区别|总结)")


def is_status_query(text: str) -> bool:
    return bool(_STATUS_RE.search(text or ""))


def is_list_query(text: str) -> bool:
    text = text or ""
    if not _LIST_RE.search(text):
        return False
    # “我学过什么关于线性代数的内容”是问答，不是列表。
    if _QA_HINT_RE.search(text):
        return False
    return True


class AgentService:
    def __init__(
        self,
        config: Config,
        db: Database,
        ingest_service: IngestService,
        qa_service: QAService,
        task_queue: Optional[TaskQueue] = None,
        logger=None,
    ):
        self.config = config
        self.db = db
        self.ingest_service = ingest_service
        self.qa_service = qa_service
        self.task_queue = task_queue
        self.logger = logger

    def handle(self, text: str, *, user_id: str = "", channel: str = "pc", prefer_queue: bool = False) -> AgentReply:
        text = (text or "").strip()
        if not text:
            return AgentReply(text="请发送 B 站课程链接，或直接提问。", kind="error")

        url = extract_bilibili_url(text)
        if url:
            return self._handle_url(url, prefer_queue=prefer_queue)

        if is_status_query(text):
            return self._handle_status()
        if is_list_query(text):
            return self._handle_list()

        try:
            answer = self.qa_service.answer(text, user_id=user_id)
        except BiliKBError as exc:
            return AgentReply(text=REDACTOR.redact(str(exc)), kind="error")
        except Exception as exc:  # pragma: no cover - 防御
            return AgentReply(text=REDACTOR.redact(f"回答失败：{exc}"), kind="error")
        return AgentReply(
            text=answer.text,
            kind="qa",
            course_ids=answer.cited_ids,
            used_llm=answer.used_llm,
        )

    def _handle_url(self, url: str, *, prefer_queue: bool) -> AgentReply:
        queue_mode = prefer_queue or self.config.app.ingest_mode == "queue"
        if queue_mode:
            if self.task_queue is None:
                return AgentReply(text="任务队列未初始化，无法异步处理。", kind="error")
            task = self.task_queue.enqueue(url)
            return AgentReply(
                text=(
                    "已加入处理队列。\n"
                    f"任务号：{task.id[:8]}\n"
                    "处理完成后会主动通知；也可以发送“任务状态”查看进度。"
                ),
                kind="ingest",
                task_id=task.id,
            )
        try:
            result = self.ingest_service.ingest_url(url)
        except BiliKBError as exc:
            return AgentReply(text=REDACTOR.redact(str(exc)), kind="error")
        except Exception as exc:  # pragma: no cover
            return AgentReply(text=REDACTOR.redact(f"处理失败：{exc}"), kind="error")
        return AgentReply(
            text=format_ingest_summary(result),
            kind="ingest",
            course_ids=[course.id for course in result.courses],
        )

    def _handle_status(self) -> AgentReply:
        if self.task_queue is None:
            return AgentReply(text="任务队列未初始化。", kind="error")
        tasks = self.task_queue.list(limit=10)
        return AgentReply(text=format_task_list(tasks), kind="status")

    def _handle_list(self) -> AgentReply:
        courses = self.db.list_courses(limit=20)
        return AgentReply(text=format_course_list(courses), kind="list", course_ids=[c.id for c in courses])

    def list_tasks(self, limit: int = 10) -> List[TaskRecord]:
        if self.task_queue is None:
            return []
        return self.task_queue.list(limit=limit)


def format_course_list(courses: List[Course]) -> str:
    if not courses:
        return "知识库还是空的。发送一个 B 站课程链接，我会先整理入库。"
    lines = [f"已入库 {len(courses)} 门课程（最多显示 20 门）："]
    for index, course in enumerate(courses, start=1):
        page_label = f" / P{course.page}" if course.page > 1 else ""
        lines.append(
            f"\n{index}. 《{course.title}》\n"
            f"   {course.bvid}{page_label}｜{course.uploader or '未知 UP 主'}｜{format_duration(course.duration_sec)}\n"
            f"   简介：{course.summary[:100]}"
        )
    return "\n".join(lines)
