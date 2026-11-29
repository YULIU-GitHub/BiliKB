"""课程库：搜索、筛选、详情、导出、删除。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...ui_service import CourseDetail, CourseItem
from ...utils import format_duration
from ..widgets.citation_card import timestamp_to_seconds
from ..widgets.status_badge import StatusBadge
from .common import confirm, error, info, make_table, open_external, page_header, table_item


class LibraryPage(QWidget):
    open_ingest = Signal()
    courses_changed = Signal()

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.page = 1
        self.page_size = int((services.config.raw.get("ui") or {}).get("page_size", 50) or 50)
        self.total = 0
        self.current_detail: CourseDetail | None = None
        self._target_id = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)
        layout.addWidget(page_header("课程库", "搜索标题、简介、大纲与转写全文；双击课程查看详情。"))

        toolbar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索标题、简介、大纲、转写…")
        self.search_input.textChanged.connect(self._on_search_changed)
        toolbar.addWidget(self.search_input, 1)
        self.source_combo = QComboBox()
        self.source_combo.addItem("全部来源", "all")
        self.source_combo.addItem("字幕", "subtitle")
        self.source_combo.addItem("Paraformer", "paraformer")
        self.source_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.source_combo)
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("入库时间（新→旧）", "created_desc")
        self.sort_combo.addItem("入库时间（旧→新）", "created_asc")
        self.sort_combo.addItem("标题", "title")
        self.sort_combo.addItem("时长（长→短）", "duration_desc")
        self.sort_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.sort_combo)
        refresh = QPushButton("刷新")
        refresh.clicked.connect(lambda: self.refresh())
        toolbar.addWidget(refresh)
        add = QPushButton("＋ 入库")
        add.setObjectName("Primary")
        add.clicked.connect(self.open_ingest.emit)
        toolbar.addWidget(add)
        layout.addLayout(toolbar)

        splitter = QSplitter(Qt.Horizontal)
        left = QFrame()
        left.setObjectName("Card")
        left.setMinimumWidth(620)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(10, 10, 10, 10)
        self.table = make_table(["标题", "BV/分P", "来源", "时长", "时间"])
        self.table.setMinimumWidth(650)
        self.table.itemSelectionChanged.connect(self._on_selection)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        left_layout.addWidget(self.table, 1)
        empty_row = QHBoxLayout()
        self.empty_label = QLabel("未找到相关课程")
        self.empty_label.setObjectName("Muted")
        empty_row.addWidget(self.empty_label)
        self.empty_button = QPushButton("去入库")
        self.empty_button.setObjectName("Primary")
        self.empty_button.clicked.connect(self.open_ingest.emit)
        empty_row.addWidget(self.empty_button)
        empty_row.addStretch(1)
        left_layout.addLayout(empty_row)
        self.empty_label.setVisible(False)
        self.empty_button.setVisible(False)
        page_row = QHBoxLayout()
        self.page_label = QLabel("第 1 / 1 页")
        self.page_label.setObjectName("Muted")
        page_row.addWidget(self.page_label)
        page_row.addStretch(1)
        self.prev_button = QPushButton("上一页")
        self.prev_button.clicked.connect(self._prev_page)
        page_row.addWidget(self.prev_button)
        self.next_button = QPushButton("下一页")
        self.next_button.clicked.connect(self._next_page)
        page_row.addWidget(self.next_button)
        left_layout.addLayout(page_row)
        splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("Card")
        right.setMinimumWidth(410)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(16, 14, 16, 14)
        right_layout.setSpacing(8)
        head = QHBoxLayout()
        self.detail_title = QLabel("选择一门课程查看详情")
        self.detail_title.setObjectName("PageTitle")
        self.detail_title.setStyleSheet("font-size:19px; font-weight:700;")
        self.detail_title.setWordWrap(True)
        head.addWidget(self.detail_title, 1)
        self.detail_badge = StatusBadge(kind="neutral")
        head.addWidget(self.detail_badge, 0, Qt.AlignTop)
        right_layout.addLayout(head)
        self.detail_meta = QLabel("")
        self.detail_meta.setObjectName("Muted")
        self.detail_meta.setWordWrap(True)
        right_layout.addWidget(self.detail_meta)

        self.tabs = QTabWidget()
        self.summary_view = QTextBrowser()
        self.summary_view.setOpenExternalLinks(True)
        self.tabs.addTab(self.summary_view, "简介")

        outline_tab = QWidget()
        outline_layout = QVBoxLayout(outline_tab)
        outline_layout.setContentsMargins(8, 8, 8, 8)
        hint = QLabel("双击大纲条目可打开 B 站对应时间。")
        hint.setObjectName("Muted")
        outline_layout.addWidget(hint)
        self.outline_tree = QTreeWidget()
        self.outline_tree.setHeaderLabels(["知识大纲", "时间"])
        self.outline_tree.itemDoubleClicked.connect(self._open_outline)
        self.outline_tree.itemClicked.connect(self._open_outline_click)
        outline_layout.addWidget(self.outline_tree, 1)
        self.tabs.addTab(outline_tab, "知识大纲")

        transcript_tab = QWidget()
        transcript_layout = QVBoxLayout(transcript_tab)
        transcript_layout.setContentsMargins(8, 8, 8, 8)
        search_row = QHBoxLayout()
        self.transcript_search = QLineEdit()
        self.transcript_search.setPlaceholderText("在转写中搜索…")
        self.transcript_search.returnPressed.connect(self._find_transcript)
        search_row.addWidget(self.transcript_search, 1)
        find_button = QPushButton("查找下一个")
        find_button.clicked.connect(self._find_transcript)
        search_row.addWidget(find_button)
        transcript_layout.addLayout(search_row)
        self.transcript_view = QTextBrowser()
        transcript_layout.addWidget(self.transcript_view, 1)
        self.tabs.addTab(transcript_tab, "转写全文")

        meta_tab = QWidget()
        meta_layout = QVBoxLayout(meta_tab)
        meta_layout.setContentsMargins(10, 10, 10, 10)
        self.metadata_view = QLabel("")
        self.metadata_view.setWordWrap(True)
        self.metadata_view.setTextInteractionFlags(Qt.TextSelectableByMouse)
        meta_layout.addWidget(self.metadata_view)
        meta_layout.addStretch(1)
        self.tabs.addTab(meta_tab, "元数据")
        right_layout.addWidget(self.tabs, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.open_button = QPushButton("打开 B 站")
        self.open_button.clicked.connect(self._open_bili)
        actions.addWidget(self.open_button)
        self.export_button = QPushButton("导出 MD")
        self.export_button.setToolTip("导出 Markdown")
        self.export_button.clicked.connect(self._export)
        actions.addWidget(self.export_button)
        self.copy_button = QPushButton("复制 ID")
        self.copy_button.setToolTip("复制课程 ID")
        self.copy_button.clicked.connect(self._copy_id)
        actions.addWidget(self.copy_button)
        self.delete_button = QPushButton("删除")
        self.delete_button.setObjectName("Danger")
        self.delete_button.setToolTip("删除课程")
        self.delete_button.clicked.connect(self._delete)
        actions.addWidget(self.delete_button)
        right_layout.addLayout(actions)
        splitter.addWidget(right)
        splitter.setSizes([620, 410])
        layout.addWidget(splitter, 1)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(lambda: self.refresh(reset_page=True))
        self._set_detail_actions(False)

    def refresh(self, reset_page: bool = False) -> None:
        if reset_page:
            self.page = 1
        query = self.search_input.text().strip()
        source = self.source_combo.currentData()
        sort = self.sort_combo.currentData()
        try:
            items, total = self.services.courses.list(
                query=query, source=source, sort=sort, page=self.page, page_size=self.page_size
            )
        except Exception as exc:  # noqa: BLE001
            error(self, "课程库加载失败", str(exc))
            return
        self.total = total
        self.empty_label.setVisible(not items)
        self.empty_button.setVisible(not items)
        pages = max(1, (total + self.page_size - 1) // self.page_size)
        if self.page > pages:
            self.page = pages
            self.refresh()
            return
        self.page_label.setText(f"第 {self.page} / {pages} 页 · 共 {total} 门")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        selected_id = ""
        current = self.table.currentRow()
        if current >= 0:
            item = self.table.item(current, 0)
            if item:
                selected_id = str(item.data(Qt.UserRole))
        self.table.blockSignals(True)
        self.table.setRowCount(len(items))
        for row, course in enumerate(items):
            page_label = f" / P{course.page}" if course.page > 1 else ""
            self.table.setItem(row, 0, table_item(course.title, course.id))
            self.table.setItem(row, 1, table_item(f"{course.bvid}{page_label}"))
            self.table.setItem(row, 2, table_item(course.source_label))
            self.table.setItem(row, 3, table_item(format_duration(course.duration_sec)))
            time_item = table_item(course.updated_at[11:16])
            time_item.setToolTip(course.updated_at)
            self.table.setItem(row, 4, time_item)
        self.table.resizeColumnsToContents()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in ((1, 130), (2, 75), (3, 65)):
            header.setSectionResizeMode(column, QHeaderView.Interactive)
            self.table.setColumnWidth(column, width)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setStretchLastSection(False)
        self.table.blockSignals(False)
        if items and (selected_id or self._target_id):
            wanted = self._target_id or selected_id
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item and str(item.data(Qt.UserRole)) == wanted:
                    self.table.selectRow(row)
                    break
        elif items:
            self.table.selectRow(0)

    def show_course(self, course_id: str) -> None:
        self._target_id = course_id
        self.search_input.blockSignals(True)
        self.search_input.clear()
        self.search_input.blockSignals(False)
        self.source_combo.blockSignals(True)
        self.source_combo.setCurrentIndex(0)
        self.source_combo.blockSignals(False)
        self.page = 1
        self.refresh()
        found = False
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and str(item.data(Qt.UserRole)) == course_id:
                self.table.selectRow(row)
                found = True
                break
        if not found:
            self._load_detail(course_id)

    def _on_search_changed(self, _text: str) -> None:
        self._search_timer.start()

    def _on_filter_changed(self, _index: int) -> None:
        self.page = 1
        self.refresh()

    def _prev_page(self) -> None:
        if self.page > 1:
            self.page -= 1
            self.refresh()

    def _next_page(self) -> None:
        self.page += 1
        self.refresh()

    def _on_selection(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 0)
        if item:
            self._target_id = str(item.data(Qt.UserRole))
            self._load_detail(self._target_id)

    def _on_double_click(self, row: int, _column: int) -> None:
        item = self.table.item(row, 0)
        if item:
            self._target_id = str(item.data(Qt.UserRole))
            self._load_detail(self._target_id)

    def _load_detail(self, course_id: str) -> None:
        detail = self.services.courses.detail(course_id)
        if not detail:
            return
        self.current_detail = detail
        self.detail_title.setText(detail.title)
        self.detail_badge.set_status(
            "subtitle" if detail.source == "subtitle" else "paraformer", detail.source_label
        )
        page_label = f" / P{detail.page}" if detail.page > 1 else ""
        self.detail_meta.setText(
            f"{detail.bvid}{page_label}  ·  {detail.uploader or '未知 UP 主'}  ·  "
            f"{format_duration(detail.duration_sec)}  ·  入库 {detail.created_at[:16]}"
        )
        self.summary_view.setPlainText(detail.summary or "（无简介）")
        self.transcript_view.setPlainText(detail.transcript_text or "（无转写）")
        self.metadata_view.setText(
            f"课程 ID：{detail.id}<br>"
            f"BV / 分 P：{detail.bvid} / P{detail.page}<br>"
            f"文本来源：{detail.source_label}（{detail.transcript_language or '未知'}）<br>"
            f"字数：{detail.char_count:,}　句子数：{detail.segment_count}<br>"
            f"创建时间：{detail.created_at}<br>更新时间：{detail.updated_at}<br>"
            f"原始链接：{detail.url}"
        )
        self.outline_tree.clear()
        for chapter in detail.outline or []:
            if not isinstance(chapter, dict):
                continue
            chapter_item = QTreeWidgetItem(
                [str(chapter.get("chapter") or ""), str(chapter.get("start") or "")]
            )
            chapter_item.setData(
                0, Qt.UserRole, (detail.bvid, detail.page, chapter.get("start") or "")
            )
            self.outline_tree.addTopLevelItem(chapter_item)
            for point in chapter.get("points") or []:
                if not isinstance(point, dict):
                    continue
                child = QTreeWidgetItem(
                    [str(point.get("title") or ""), str(point.get("start") or "")]
                )
                child.setToolTip(0, str(point.get("detail") or ""))
                child.setData(
                    0,
                    Qt.UserRole,
                    (detail.bvid, detail.page, point.get("start") or chapter.get("start") or ""),
                )
                chapter_item.addChild(child)
            chapter_item.setExpanded(True)
        self.outline_tree.resizeColumnToContents(0)
        self._set_detail_actions(True)

    def _set_detail_actions(self, enabled: bool) -> None:
        for button in (self.open_button, self.export_button, self.copy_button, self.delete_button):
            button.setEnabled(enabled)

    def _open_outline_click(self, item: QTreeWidgetItem, column: int) -> None:
        if column == 1:
            self._open_outline(item, column)

    def _open_outline(self, item: QTreeWidgetItem, _column: int) -> None:
        data = item.data(0, Qt.UserRole)
        if not data or not self.current_detail:
            return
        bvid, page, stamp = data
        seconds = timestamp_to_seconds(stamp) if stamp else 0
        open_external(f"https://www.bilibili.com/video/{bvid}?p={page}&t={seconds}")

    def _open_bili(self) -> None:
        if self.current_detail:
            open_external(self.current_detail.url)

    def _find_transcript(self) -> None:
        text = self.transcript_search.text().strip()
        if not text:
            return
        if not self.transcript_view.find(text):
            self.transcript_view.moveCursor(QTextCursor.Start)
            if not self.transcript_view.find(text):
                info(self, "未找到", f"转写中没有找到「{text}」。")

    def _export(self) -> None:
        if not self.current_detail:
            return
        try:
            path = self.services.courses.export(self.current_detail.id)
            info(self, "导出成功", f"已导出到：\n{path}")
        except Exception as exc:  # noqa: BLE001
            error(self, "导出失败", str(exc))

    def _copy_id(self) -> None:
        if not self.current_detail:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.current_detail.id)
        info(self, "已复制", self.current_detail.id)

    def _delete(self) -> None:
        if not self.current_detail:
            return
        if not confirm(
            self,
            "删除课程",
            f"确定删除《{self.current_detail.title}》？\n数据库记录会删除，音频文件不会删除。",
        ):
            return
        if self.services.courses.delete(self.current_detail.id):
            self.current_detail = None
            self.detail_title.setText("选择一门课程查看详情")
            self.detail_meta.setText("")
            self.summary_view.clear()
            self.transcript_view.clear()
            self.outline_tree.clear()
            self.metadata_view.clear()
            self._set_detail_actions(False)
            self.refresh()
            self.courses_changed.emit()
            info(self, "已删除", "课程记录已删除。")
