"""任务中心自动刷新线程。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ...security import REDACTOR


class TaskPollWorker(QThread):
    refreshed = Signal(object)
    failed = Signal(str)

    def __init__(self, services, status: str, page: int, page_size: int, interval_sec: int = 5, parent=None):
        super().__init__(parent)
        self.services = services
        self.status = status
        self.page = page
        self.page_size = page_size
        self.interval_sec = max(2, int(interval_sec))
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run(self):
        while self._running:
            try:
                items, total = self.services.tasks.list(self.status, self.page, self.page_size)
                self.refreshed.emit((items, total))
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(REDACTOR.redact(str(exc)))
            for _ in range(self.interval_sec * 10):
                if not self._running:
                    return
                self.msleep(100)
