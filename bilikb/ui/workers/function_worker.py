"""通用后台函数线程。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ...security import REDACTOR


class FunctionWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, func, parent=None):
        super().__init__(parent)
        self._func = func

    def run(self):
        try:
            self.succeeded.emit(self._func())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(REDACTOR.redact(str(exc)))
