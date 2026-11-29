"""课程卡片。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ...ui_service import CourseItem
from ...utils import format_duration
from .status_badge import StatusBadge


class CourseCard(QFrame):
    open_requested = Signal(str)
    export_requested = Signal(str)

    def __init__(self, course: CourseItem | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.course = course
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(7)

        top = QHBoxLayout()
        self.title_label = QLabel("课程标题")
        self.title_label.setObjectName("CardTitle")
        self.title_label.setWordWrap(True)
        top.addWidget(self.title_label, 1)
        self.badge = StatusBadge(kind="neutral")
        top.addWidget(self.badge, 0, Qt.AlignTop)
        layout.addLayout(top)

        self.meta_label = QLabel("")
        self.meta_label.setObjectName("Muted")
        self.meta_label.setWordWrap(True)
        layout.addWidget(self.meta_label)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setStyleSheet("color: #475467; line-height: 1.5;")
        layout.addWidget(self.summary_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.open_button = QPushButton("查看详情")
        self.open_button.setCursor(Qt.PointingHandCursor)
        self.open_button.clicked.connect(self._open)
        buttons.addWidget(self.open_button)
        self.export_button = QPushButton("导出 Markdown")
        self.export_button.setCursor(Qt.PointingHandCursor)
        self.export_button.clicked.connect(self._export)
        buttons.addWidget(self.export_button)
        layout.addLayout(buttons)

        if course is not None:
            self.set_course(course)

    def set_course(self, course: CourseItem) -> None:
        self.course = course
        self.title_label.setText(course.title)
        page_label = f" / P{course.page}" if course.page > 1 else ""
        self.meta_label.setText(
            f"{course.bvid}{page_label}  ·  {course.uploader or '未知 UP 主'}  ·  "
            f"{format_duration(course.duration_sec)}  ·  {course.source_label}"
        )
        kind = "subtitle" if course.source == "subtitle" else "paraformer"
        self.badge.set_status(kind, course.source_label)
        self.summary_label.setText("")
        self.export_button.setVisible(True)

    def set_summary(self, text: str) -> None:
        self.summary_label.setText(text or "")

    def _open(self) -> None:
        if self.course:
            self.open_requested.emit(self.course.id)

    def _export(self) -> None:
        if self.course:
            self.export_requested.emit(self.course.id)
