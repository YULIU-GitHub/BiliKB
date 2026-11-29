"""入库线程（同步处理或加入队列）。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ...security import REDACTOR


class IngestWorker(QThread):
    progress = Signal(dict)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, services, url: str, page_ids, mode: str, parent=None):
        super().__init__(parent)
        self.services = services
        self.url = url
        self.page_ids = page_ids
        self.mode = mode

    def stop_waiting(self) -> None:
        self.services.ingest.stop_waiting()

    def run(self):
        try:
            result = self.services.ingest.start(
                self.url, self.page_ids, self.mode, progress_cb=self.progress.emit
            )
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(REDACTOR.redact(str(exc)))
