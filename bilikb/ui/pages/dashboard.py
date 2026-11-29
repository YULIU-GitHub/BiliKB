"""仪表盘。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...utils import format_duration
from .common import make_table, page_header, table_item


class StatCard(QFrame):
    def __init__(self, label: str, accent: str = "#2F6BFF", parent=None):
        super().__init__(parent)
        self.setObjectName("StatCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(2)
        self.number = QLabel("0")
        self.number.setObjectName("StatNumber")
        self.number.setStyleSheet(f"color: {accent};")
        self.label = QLabel(label)
        self.label.setObjectName("StatLabel")
        layout.addWidget(self.number)
        layout.addWidget(self.label)

    def set_value(self, value) -> None:
        self.number.setText(str(value))


class DashboardPage(QWidget):
    navigate = Signal(str)
    open_course = Signal(str)
    open_task = Signal(str)

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(16)
        layout.addWidget(page_header("仪表盘", "课程知识库概览与快捷入口"))

        cards = QGridLayout()
        cards.setSpacing(12)
        self.course_card = StatCard("课程总数")
        self.subtitle_card = StatCard("字幕课程", "#12B76A")
        self.asr_card = StatCard("ASR 课程", "#F79009")
        self.chars_card = StatCard("累计转写字数", "#7A5AF8")
        cards.addWidget(self.course_card, 0, 0)
        cards.addWidget(self.subtitle_card, 0, 1)
        cards.addWidget(self.asr_card, 0, 2)
        cards.addWidget(self.chars_card, 0, 3)
        layout.addLayout(cards)

        lists = QHBoxLayout()
        lists.setSpacing(14)
        recent_box = QFrame()
        recent_box.setObjectName("Card")
        recent_layout = QVBoxLayout(recent_box)
        recent_layout.setContentsMargins(14, 12, 14, 12)
        recent_layout.setSpacing(8)
        recent_title = QLabel("最近入库")
        recent_title.setObjectName("SectionTitle")
        recent_layout.addWidget(recent_title)
        self.recent_table = make_table(["标题", "BV/分P", "来源", "时间"])
        self.recent_table.setMinimumHeight(220)
        recent_layout.addWidget(self.recent_table, 1)
        lists.addWidget(recent_box, 3)

        task_box = QFrame()
        task_box.setObjectName("Card")
        task_layout = QVBoxLayout(task_box)
        task_layout.setContentsMargins(14, 12, 14, 12)
        task_layout.setSpacing(8)
        task_title = QLabel("最近任务")
        task_title.setObjectName("SectionTitle")
        task_layout.addWidget(task_title)
        self.task_table = make_table(["状态", "阶段", "链接", "时间"])
        self.task_table.setMinimumHeight(220)
        task_layout.addWidget(self.task_table, 1)
        lists.addWidget(task_box, 2)
        layout.addLayout(lists, 1)

        quick = QHBoxLayout()
        quick.setSpacing(10)
        for text, target in (
            ("＋ 入库新课程", "ingest"),
            ("✎ 去提问", "qa"),
            ("▤ 打开课程库", "library"),
            ("◷ 打开任务中心", "tasks"),
        ):
            button = QPushButton(text)
            button.setObjectName("Primary" if target == "ingest" else "")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, page=target: self.navigate.emit(page))
            quick.addWidget(button)
        quick.addStretch(1)
        refresh = QPushButton("刷新")
        refresh.setCursor(Qt.PointingHandCursor)
        refresh.clicked.connect(self.refresh)
        quick.addWidget(refresh)
        layout.addLayout(quick)

        self.recent_table.cellDoubleClicked.connect(self._open_recent)
        self.task_table.cellDoubleClicked.connect(self._open_task)

    def refresh(self) -> None:
        try:
            stats = self.services.courses.stats()
            self.course_card.set_value(stats.get("courses", 0))
            self.subtitle_card.set_value(stats.get("subtitle_courses", 0))
            self.asr_card.set_value(stats.get("paraformer_courses", 0))
            self.chars_card.set_value(f"{int(stats.get('transcript_chars', 0)):,}")

            courses = self.services.courses.recent(10)
            self.recent_table.setRowCount(len(courses))
            for row, course in enumerate(courses):
                page_label = f" / P{course.page}" if course.page > 1 else ""
                self.recent_table.setItem(row, 0, table_item(course.title, course.id))
                self.recent_table.setItem(row, 1, table_item(f"{course.bvid}{page_label}"))
                self.recent_table.setItem(row, 2, table_item(course.source_label))
                self.recent_table.setItem(row, 3, table_item(course.updated_at[:16]))
            self._fit_table(self.recent_table, 0)

            tasks = self.services.tasks.recent(10)
            self.task_table.setRowCount(len(tasks))
            for row, task in enumerate(tasks):
                self.task_table.setItem(row, 0, table_item(task.status_label, task.id))
                self.task_table.setItem(row, 1, table_item(task.stage))
                self.task_table.setItem(row, 2, table_item(task.source_url))
                self.task_table.setItem(row, 3, table_item(task.updated_at[:16]))
            self._fit_table(self.task_table, 2)
        except Exception as exc:  # noqa: BLE001
            self.course_card.set_value("—")
            self.subtitle_card.set_value("—")
            self.asr_card.set_value("—")
            self.chars_card.set_value("—")

    @staticmethod
    def _fit_table(table, stretch_column: int) -> None:
        table.resizeColumnsToContents()
        header = table.horizontalHeader()
        for column in range(table.columnCount()):
            if column == stretch_column:
                header.setSectionResizeMode(column, QHeaderView.Stretch)
            else:
                header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setStretchLastSection(False)

    def _open_recent(self, row: int, _column: int) -> None:
        item = self.recent_table.item(row, 0)
        if item:
            self.open_course.emit(str(item.data(Qt.UserRole)))

    def _open_task(self, row: int, _column: int) -> None:
        item = self.task_table.item(row, 0)
        if item:
            self.open_task.emit(str(item.data(Qt.UserRole)))
