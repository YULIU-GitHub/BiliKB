"""只读日志面板，所有文本经 REDACTOR 脱敏。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ...security import REDACTOR


class LogPanel(QFrame):
    def __init__(self, log_dir: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.log_dir = log_dir
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        header = QHBoxLayout()
        title = QLabel("运行日志")
        title.setObjectName("CardTitle")
        header.addWidget(title)
        header.addStretch(1)
        for text, slot in (
            ("复制", self.copy),
            ("清空", self.clear),
            ("打开日志目录", self.open_log_dir),
        ):
            button = QPushButton(text)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(slot)
            header.addWidget(button)
        layout.addLayout(header)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(3000)
        self.view.setFont(QFont("Consolas", 9))
        self.view.setPlaceholderText("入库、转写、问答与任务日志会显示在这里（自动脱敏）")
        layout.addWidget(self.view, 1)

    def append(self, text: str) -> None:
        if not text:
            return
        redacted = REDACTOR.redact(text)
        scrollbar = self.view.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum() - 4
        self.view.appendPlainText(redacted)
        if at_bottom:
            scrollbar.setValue(scrollbar.maximum())

    def clear(self) -> None:
        self.view.clear()

    def copy(self) -> None:
        self.view.selectAll()
        self.view.copy()
        self.view.moveCursor(self.view.textCursor().End)

    def open_log_dir(self) -> None:
        target = Path(self.log_dir) if self.log_dir else None
        if target and target.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
