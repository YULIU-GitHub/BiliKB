"""问答引用课程卡片。"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ...ui_service import Citation
from .status_badge import StatusBadge


def timestamp_to_seconds(value: str) -> int:
    text = value.strip("[]")
    parts = [int(part) for part in text.split(":") if part.isdigit()]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return 0


class CitationCard(QFrame):
    open_course = Signal(str)
    open_url = Signal(str)

    def __init__(self, citation: Citation, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.citation = citation
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        top = QHBoxLayout()
        title = QLabel(citation.title)
        title.setObjectName("CardTitle")
        title.setWordWrap(True)
        top.addWidget(title, 1)
        badge = StatusBadge(
            "字幕" if citation.source == "subtitle" else "Paraformer",
            kind="subtitle" if citation.source == "subtitle" else "paraformer",
        )
        top.addWidget(badge, 0, Qt.AlignTop)
        layout.addLayout(top)

        page_label = f" / P{citation.page}" if citation.page > 1 else ""
        meta = QLabel(f"{citation.bvid}{page_label}")
        meta.setObjectName("Muted")
        layout.addWidget(meta)

        if citation.timestamps:
            row = QHBoxLayout()
            row.setSpacing(6)
            for value in citation.timestamps[:6]:
                chip = QPushButton(value)
                chip.setCursor(Qt.PointingHandCursor)
                chip.setStyleSheet(
                    "QPushButton { background:#EFF8FF; color:#2E90FA; border:none; "
                    "border-radius:8px; padding:3px 8px; font-size:11px; }"
                    "QPushButton:hover { background:#D1E9FF; }"
                )
                seconds = timestamp_to_seconds(value)
                chip.clicked.connect(
                    lambda _checked=False, s=seconds: self.open_url.emit(
                        f"{citation.url}{'&' if '?' in citation.url else '?'}t={s}"
                    )
                )
                row.addWidget(chip)
            row.addStretch(1)
            layout.addLayout(row)

        actions = QHBoxLayout()
        actions.addStretch(1)
        open_button = QPushButton("查看课程")
        open_button.setCursor(Qt.PointingHandCursor)
        open_button.clicked.connect(lambda: self.open_course.emit(citation.course_id))
        actions.addWidget(open_button)
        bili_button = QPushButton("打开 B 站")
        bili_button.setCursor(Qt.PointingHandCursor)
        bili_button.clicked.connect(lambda: self.open_url.emit(citation.url))
        actions.addWidget(bili_button)
        layout.addLayout(actions)
