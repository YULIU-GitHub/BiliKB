"""入库页：解析预览 → 选择分 P → 同步/队列入库。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...ui_service import IngestResult, ParseResult
from ...utils import format_duration
from ..widgets.course_card import CourseCard
from ..widgets.progress_panel import ProgressPanel
from ..workers import IngestWorker, ParseWorker
from .common import error, info, make_table, page_header, table_item, warning

STATUS_COLORS = {
    "official": QColor("#12B76A"),
    "ai": QColor("#2E90FA"),
    "none": QColor("#F79009"),
    "login_required": QColor("#F04438"),
    "unknown": QColor("#667085"),
}


class IngestPage(QWidget):
    completed = Signal()
    open_course = Signal(str)

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.parse_result: ParseResult | None = None
        self.parse_worker = None
        self.ingest_worker = None

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)
        layout.addWidget(
            page_header(
                "入库新课程",
                "粘贴 B 站链接，先解析标题/分 P/字幕状态，再选择分 P 入库。未指定 p 时默认处理全部分 P。",
            )
        )

        url_card = QFrame()
        url_card.setObjectName("Card")
        url_layout = QVBoxLayout(url_card)
        url_layout.setContentsMargins(14, 12, 14, 12)
        url_layout.setSpacing(8)
        url_row = QHBoxLayout()
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.bilibili.com/video/BV... 或 BV 号 / b23.tv 短链")
        self.url_input.returnPressed.connect(self.parse)
        url_row.addWidget(self.url_input, 1)
        self.parse_button = QPushButton("解析")
        self.parse_button.setObjectName("Primary")
        self.parse_button.setCursor(Qt.PointingHandCursor)
        self.parse_button.clicked.connect(self.parse)
        url_row.addWidget(self.parse_button)
        self.clear_button = QPushButton("清空")
        self.clear_button.clicked.connect(self.clear)
        url_row.addWidget(self.clear_button)
        url_layout.addLayout(url_row)
        self.audio_label = QLabel(f"音频下载目录：{services.config.bilibili.audio_download_dir}")
        self.audio_label.setObjectName("Muted")
        url_layout.addWidget(self.audio_label)
        layout.addWidget(url_card)

        self.preview_card = QFrame()
        self.preview_card.setObjectName("Card")
        preview_layout = QVBoxLayout(self.preview_card)
        preview_layout.setContentsMargins(14, 12, 14, 12)
        preview_layout.setSpacing(8)
        preview_header = QHBoxLayout()
        self.preview_title = QLabel("解析结果")
        self.preview_title.setObjectName("SectionTitle")
        preview_header.addWidget(self.preview_title, 1)
        self.multi_hint = QLabel("")
        self.multi_hint.setObjectName("Muted")
        preview_header.addWidget(self.multi_hint)
        preview_layout.addLayout(preview_header)
        self.meta_label = QLabel("")
        self.meta_label.setWordWrap(True)
        preview_layout.addWidget(self.meta_label)
        self.pages_table = make_table(["选择", "P", "标题", "时长", "字幕状态"])
        self.pages_table.setMinimumHeight(180)
        preview_layout.addWidget(self.pages_table, 1)
        options = QHBoxLayout()
        self.only_selected = QCheckBox("仅处理选中分 P")
        self.only_selected.setChecked(True)
        options.addWidget(self.only_selected)
        options.addSpacing(12)
        options.addWidget(QLabel("模式"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("同步处理", "sync")
        self.mode_combo.addItem("加入队列", "queue")
        options.addWidget(self.mode_combo)
        options.addStretch(1)
        self.start_button = QPushButton("开始入库")
        self.start_button.setObjectName("Primary")
        self.start_button.setCursor(Qt.PointingHandCursor)
        self.start_button.clicked.connect(self.start)
        options.addWidget(self.start_button)
        self.stop_button = QPushButton("停止等待")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_waiting)
        options.addWidget(self.stop_button)
        preview_layout.addLayout(options)
        self.preview_card.setVisible(False)
        layout.addWidget(self.preview_card)

        self.progress_panel = ProgressPanel(str(services.config.app.log_dir))
        layout.addWidget(self.progress_panel, 1)

        self.result_card = QFrame()
        self.result_card.setObjectName("Card")
        result_layout = QVBoxLayout(self.result_card)
        result_layout.setContentsMargins(14, 12, 14, 12)
        result_layout.setSpacing(8)
        self.result_title = QLabel("处理结果")
        self.result_title.setObjectName("SectionTitle")
        result_layout.addWidget(self.result_title)
        self.result_summary = QLabel("")
        self.result_summary.setWordWrap(True)
        result_layout.addWidget(self.result_summary)
        retry_row = QHBoxLayout()
        retry_row.addStretch(1)
        self.retry_button = QPushButton("重试")
        self.retry_button.setObjectName("Primary")
        self.retry_button.setVisible(False)
        self.retry_button.clicked.connect(self.start)
        retry_row.addWidget(self.retry_button)
        result_layout.addLayout(retry_row)
        self.result_cards = QVBoxLayout()
        self.result_cards.setSpacing(8)
        result_layout.addLayout(self.result_cards)
        self.result_card.setVisible(False)
        layout.addWidget(self.result_card)
        layout.addStretch(1)
        self.scroll.setWidget(content)
        root_layout.addWidget(self.scroll)

    # ------------------------------------------------------------------ parse
    def parse(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            warning(self, "缺少链接", "请先粘贴 B 站视频链接。")
            return
        self.parse_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.preview_card.setVisible(False)
        self.progress_panel.start_busy()
        self.progress_panel.log_panel.append(f"开始解析：{url}")
        self.parse_worker = ParseWorker(self.services, url, self)
        self.parse_worker.progress.connect(self._on_parse_progress)
        self.parse_worker.done.connect(self._on_parsed)
        self.parse_worker.failed.connect(self._on_parse_failed)
        self.parse_worker.start()

    def _on_parse_progress(self, event: dict) -> None:
        self.progress_panel.update_event(event)

    def _on_parsed(self, result: ParseResult) -> None:
        self.parse_result = result
        self.parse_button.setEnabled(True)
        self.start_button.setEnabled(True)
        self.progress_panel.finish(True, "解析完成")
        self.preview_card.setVisible(True)
        page_label = "多 P" if result.is_multi else "单 P"
        self.multi_hint.setText(page_label)
        self.meta_label.setText(
            f"<b>{result.title}</b><br>"
            f"{result.bv}  ·  {result.uploader or '未知 UP 主'}  ·  "
            f"{format_duration(result.duration_sec)}  ·  共 {len(result.pages)} 个分 P"
            + ("<br><span style='color:#F04438'>部分分 P 需要登录 cookies</span>" if result.need_cookies else "")
        )
        self.pages_table.setRowCount(len(result.pages))
        for row, page in enumerate(result.pages):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Checked)
            self.pages_table.setItem(row, 0, check)
            self.pages_table.setItem(row, 1, table_item(page.page))
            self.pages_table.setItem(row, 2, table_item(page.title))
            self.pages_table.setItem(row, 3, table_item(format_duration(page.duration_sec)))
            status = QTableWidgetItem(page.subtitle_label)
            status.setForeground(STATUS_COLORS.get(page.subtitle_status, QColor("#667085")))
            status.setToolTip(page.reason or page.subtitle_label)
            self.pages_table.setItem(row, 4, status)
        self.pages_table.resizeColumnsToContents()
        self.pages_table.horizontalHeader().setStretchLastSection(True)

    def _on_parse_failed(self, message: str) -> None:
        self.parse_button.setEnabled(True)
        self.progress_panel.finish(False, message)
        error(self, "解析失败", message)

    # ------------------------------------------------------------------ start
    def _selected_pages(self) -> list[int]:
        if not self.parse_result:
            return []
        if not self.only_selected.isChecked():
            return self.parse_result.page_ids
        selected = []
        for row in range(self.pages_table.rowCount()):
            item = self.pages_table.item(row, 0)
            if item and item.checkState() == Qt.CheckState.Checked:
                page_item = self.pages_table.item(row, 1)
                if page_item:
                    selected.append(int(page_item.text()))
        return selected

    def start(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            warning(self, "缺少链接", "请先粘贴 B 站链接。")
            return
        mode = self.mode_combo.currentData()
        pages = self._selected_pages()
        if self.parse_result and not pages:
            warning(self, "未选择分 P", "请至少勾选一个分 P，或取消“仅处理选中分 P”。")
            return
        if mode == "sync" and not self.services.context.has_credentials:
            missing = "、".join(self.services.context.missing_credentials)
            warning(
                self,
                "缺少凭证",
                f"同步入库需要 {missing}。请先在设置页检查环境变量，或改用“加入队列”。",
            )
            return
        self._clear_result_cards()
        self.result_card.setVisible(False)
        self.retry_button.setVisible(False)
        self.progress_panel.reset()
        self.progress_panel.start_busy()
        self.progress_panel.log_panel.append(
            f"开始{'排队' if mode == 'queue' else '同步'}入库：{url}"
        )
        self.start_button.setEnabled(False)
        self.parse_button.setEnabled(False)
        self.stop_button.setEnabled(mode == "sync")
        self.ingest_worker = IngestWorker(self.services, url, pages or None, mode, self)
        self.ingest_worker.progress.connect(self.progress_panel.update_event)
        self.ingest_worker.done.connect(self._on_ingest_done)
        self.ingest_worker.failed.connect(self._on_ingest_failed)
        self.ingest_worker.start()

    def _on_ingest_done(self, result: IngestResult) -> None:
        self.start_button.setEnabled(True)
        self.parse_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        if result.queued:
            self.progress_panel.finish(True, "已加入队列")
            info(
                self,
                "已加入队列",
                f"任务数：{len(result.task_ids)}\n"
                + "\n".join(f"· {task_id[:8]}" for task_id in result.task_ids)
                + "\n\n可到任务中心查看进度。",
            )
            self.completed.emit()
            return
        ok = result.ok and not result.stopped
        self.progress_panel.finish(ok, f"成功 {result.success_count} / 失败 {result.fail_count}")
        self.result_card.setVisible(True)
        self.result_summary.setTextFormat(Qt.RichText)
        self.result_summary.setText(
            f"成功 <b>{result.success_count}</b> 个分 P，失败 <b>{result.fail_count}</b> 个，"
            f"耗时 {result.elapsed_ms / 1000:.1f} 秒"
            + ("（已停止等待）" if result.stopped else "")
        )
        for course in result.courses:
            card = CourseCard(course)
            detail = self.services.courses.detail(course.id)
            if detail:
                card.set_summary(f"字数 {detail.char_count:,}　·　{detail.summary[:200]}")
            card.open_requested.connect(self.open_course.emit)
            card.export_requested.connect(self._export_course)
            self.result_cards.addWidget(card)
        if result.errors:
            code = f"（错误码：{result.error_code}）" if result.error_code else ""
            label = QLabel(
                f"失败原因{code}：\n" + "\n".join(f"· {item}" for item in result.errors)
            )
            label.setWordWrap(True)
            label.setStyleSheet("color:#F04438;")
            self.result_cards.addWidget(label)
            self.retry_button.setVisible(True)
        if result.notes:
            label = QLabel("提示：" + "；".join(result.notes))
            label.setWordWrap(True)
            label.setObjectName("Muted")
            self.result_cards.addWidget(label)
        from PySide6.QtCore import QTimer

        QTimer.singleShot(
            60,
            lambda: self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().maximum()
            ),
        )
        self.completed.emit()

    def _on_ingest_failed(self, message: str) -> None:
        self.start_button.setEnabled(True)
        self.parse_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.progress_panel.finish(False, message)
        self.result_card.setVisible(True)
        self.result_summary.setTextFormat(Qt.RichText)
        self.result_summary.setText(f"<span style='color:#F04438'>入库失败：{message}</span>")
        self.retry_button.setVisible(True)
        error(self, "入库失败", message)

    def stop_waiting(self) -> None:
        if self.ingest_worker and self.ingest_worker.isRunning():
            self.ingest_worker.stop_waiting()
            self.progress_panel.log_panel.append("已请求停止等待：当前分 P 完成后不再处理后续分 P。")
            self.stop_button.setEnabled(False)

    def _clear_result_cards(self) -> None:
        while self.result_cards.count():
            item = self.result_cards.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _export_course(self, course_id: str) -> None:
        try:
            path = self.services.courses.export(course_id)
            info(self, "导出成功", f"已导出到：\n{path}")
        except Exception as exc:  # noqa: BLE001
            error(self, "导出失败", str(exc))

    def clear(self) -> None:
        self.url_input.clear()
        self.parse_result = None
        self.preview_card.setVisible(False)
        self.result_card.setVisible(False)
        self.pages_table.setRowCount(0)
        self.progress_panel.reset()
        self._clear_result_cards()
