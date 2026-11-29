"""B 站链接解析线程（只探测元数据/字幕状态，不触发 LLM/ASR）。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ...security import REDACTOR


class ParseWorker(QThread):
    progress = Signal(dict)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, services, url: str, parent=None):
        super().__init__(parent)
        self.services = services
        self.url = url

    def run(self):
        try:
            result = self.services.ingest.parse(self.url, progress_cb=self.progress.emit)
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(REDACTOR.redact(str(exc)))
