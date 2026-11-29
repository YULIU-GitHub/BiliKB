"""任务队列、后台 worker 与完成通知。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable, List, Optional

from .config import Config
from .db import Database
from .errors import BiliKBError
from .models import TaskRecord
from .security import REDACTOR
from .utils import format_duration, now_iso
from .wechat import WeChatDelivery, build_notification


class Notifier:
    def __init__(self, config: Config, delivery: Optional[WeChatDelivery] = None, logger=None):
        self.config = config
        self.delivery = delivery
        self.logger = logger
        self.outbox = Path(config.app.data_dir) / "notifications" / "outbox.jsonl"

    def _append(self, task: TaskRecord, message: str, ok: bool) -> None:
        try:
            self.outbox.parent.mkdir(parents=True, exist_ok=True)
            record = {
                "ts": now_iso(),
                "task_id": task.id,
                "status": task.status,
                "ok": ok,
                "source_url": task.source_url,
                "message": message,
            }
            with self.outbox.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            if self.logger:
                self.logger.warning("写入通知 outbox 失败（不影响主流程）")

    def notify_success(self, task: TaskRecord, course_titles: List[str], detail: str = "") -> None:
        message = build_notification(
            ok=True,
            title=course_titles[0] if course_titles else task.source_url,
            source_url=task.source_url,
            course_titles=course_titles,
            detail=detail,
        )
        self._send(task, message, ok=True)

    def notify_failure(self, task: TaskRecord, reason: str) -> None:
        message = build_notification(
            ok=False,
            title=task.source_url,
            source_url=task.source_url,
            detail=reason,
        )
        self._send(task, message, ok=False)

    def _send(self, task: TaskRecord, message: str, ok: bool) -> None:
        self._append(task, message, ok)
        if not self.config.wechat.enabled or not self.config.wechat.notify_on_task_complete:
            return
        if self.delivery is None:
            return
        result = self.delivery.send_long(message)
        if self.logger:
            level = "info" if result.sent else "warning"
            getattr(self.logger, level)(f"微信通知：{result.message}")


class TaskQueue:
    def __init__(self, db: Database, config: Config):
        self.db = db
        self.config = config

    def enqueue(self, url: str) -> TaskRecord:
        return self.db.create_task("ingest", url)

    def list(self, status: Optional[str] = None, limit: int = 50) -> List[TaskRecord]:
        return self.db.list_tasks(status=status, limit=limit)

    def get(self, task_id: str) -> Optional[TaskRecord]:
        return self.db.get_task(task_id)


class Worker:
    def __init__(
        self,
        config: Config,
        db: Database,
        ingest_service,
        notifier: Optional[Notifier] = None,
        logger=None,
    ):
        self.config = config
        self.db = db
        self.ingest_service = ingest_service
        self.notifier = notifier
        self.logger = logger
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run_once(self) -> bool:
        task = self.db.claim_next_task()
        if task is None:
            return False
        self.db.update_task(task.id, stage="running", message="开始处理")
        if self.logger:
            self.logger.info(f"开始任务 {task.id}：{task.source_url}")

        def progress(stage: str, message: str) -> None:
            self.db.update_task(task.id, stage=stage, message=REDACTOR.redact(message))

        try:
            result = self.ingest_service.ingest_url(task.source_url, task_id=task.id, progress=progress)
            titles = [course.title for course in result.courses]
            message = f"已入库 {len(result.courses)} 个分 P"
            if result.errors:
                message += "；部分失败：" + "；".join(result.errors[:3])
            self.db.update_task(
                task.id,
                status="succeeded",
                stage="done",
                message=REDACTOR.redact(message),
                course_id=result.courses[0].id if result.courses else "",
            )
            if self.notifier:
                updated = self.db.get_task(task.id) or task
                self.notifier.notify_success(updated, titles, detail=message)
            if self.logger:
                self.logger.info(f"任务完成 {task.id}：{message}")
            return True
        except BiliKBError as exc:
            reason = REDACTOR.redact(str(exc))
            self.db.update_task(
                task.id, status="failed", stage="failed", message=reason, error_code=exc.code
            )
            if self.notifier:
                updated = self.db.get_task(task.id) or task
                self.notifier.notify_failure(updated, reason)
            if self.logger:
                self.logger.warning(f"任务失败 {task.id}：{reason}")
            return True
        except Exception as exc:  # pragma: no cover - 防御
            reason = REDACTOR.redact(f"未预期错误：{exc}")
            self.db.update_task(
                task.id, status="failed", stage="failed", message=reason, error_code="unexpected"
            )
            if self.notifier:
                updated = self.db.get_task(task.id) or task
                self.notifier.notify_failure(updated, reason)
            if self.logger:
                self.logger.exception(f"任务异常 {task.id}：{reason}")
            return True

    def run_forever(self, poll_interval: float = 2.0) -> None:
        if self.logger:
            self.logger.info("worker 已启动，等待任务…")
        while not self._stop.is_set():
            worked = self.run_once()
            if not worked:
                self._stop.wait(max(0.5, float(poll_interval)))


def format_task_list(tasks: List[TaskRecord]) -> str:
    if not tasks:
        return "当前没有任务。发送 B 站课程链接即可创建入库任务。"
    icons = {
        "queued": "⏳ 排队中",
        "running": "🔄 处理中",
        "succeeded": "✅ 已完成",
        "failed": "❌ 失败",
        "canceled": "⛔ 已取消",
    }
    lines = [f"共 {len(tasks)} 个任务："]
    for task in tasks:
        lines.append(
            f"\n{icons.get(task.status, task.status)}｜{task.id[:8]}\n"
            f"  链接：{task.source_url}\n"
            f"  阶段：{task.stage}"
            + (f"｜{task.message}" if task.message else "")
            + (f"\n  错误码：{task.error_code}" if task.error_code else "")
        )
    return "\n".join(lines)


def format_task_detail(task: TaskRecord) -> str:
    lines = [
        f"任务 {task.id}",
        f"状态：{task.status}",
        f"阶段：{task.stage}",
        f"链接：{task.source_url}",
        f"创建：{task.created_at}",
        f"更新：{task.updated_at}",
    ]
    if task.message:
        lines.append(f"信息：{task.message}")
    if task.error_code:
        lines.append(f"错误码：{task.error_code}")
    return "\n".join(lines)
