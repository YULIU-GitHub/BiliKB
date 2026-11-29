"""问答线程。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ...security import REDACTOR


class AskWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, services, question: str, user_id: str, use_llm: bool, parent=None):
        super().__init__(parent)
        self.services = services
        self.question = question
        self.user_id = user_id
        self.use_llm = use_llm

    def run(self):
        try:
            self.done.emit(self.services.qa.ask(self.question, self.user_id, self.use_llm))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(REDACTOR.redact(str(exc)))
