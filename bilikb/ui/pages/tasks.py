"""任务中心：队列状态、失败原因、重试、取消、立即处理。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...ui_service import TaskItem
from ..widgets.status_badge import StatusBadge
from ..workers import FunctionWorker, TaskPollWorker
from .common import confirm, info, make_table, open_local, page_header, table_item, warning


class TasksPage(QWidget):
    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.page = 1
        self.page_size = int((services.config.raw.get("ui") or {}).get("page_size", 50) or 50)
        self.auto_interval = int(
            (services.config.raw.get("ui") or {}).get("task_auto_refresh_sec", 5) or 5
        )
        self.total = 0
        self.selected_id = ""
        self.poll_worker = None
        self.function_worker = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)
        layout.addWidget(
            page_header("任务中心", "查看队列任务状态；失败任务可重试，排队任务可取消。")
        )

        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("状态"))
        self.status_combo = QComboBox()
        for label, value in (
            ("全部", "all"),
            ("排队中", "queued"),
            ("运行中", "running"),
            ("成功", "succeeded"),
            ("失败", "failed"),
            ("已取消", "canceled"),
        ):
            self.status_combo.addItem(label, value)
        self.status_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.status_combo)
        self.auto_refresh = QCheckBox(f"自动刷新（{self.auto_interval} 秒）")
        self.auto_refresh.setChecked(True)
        self.auto_refresh.toggled.connect(self._toggle_auto)
        toolbar.addWidget(self.auto_refresh)
        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh)
        toolbar.addWidget(refresh)
        toolbar.addStretch(1)
        self.run_button = QPushButton("立即处理队列")
        self.run_button.setObjectName("Primary")
        self.run_button.clicked.connect(self.run_once)
        toolbar.addWidget(self.run_button)
        layout.addLayout(toolbar)

        self.table = make_table(["任务 ID", "课程/链接", "模式", "状态", "阶段", "创建时间", "错误摘要"])
        self.table.itemSelectionChanged.connect(self._on_selection)
        layout.addWidget(self.table, 2)

        detail = QFrame()
        detail.setObjectName("Card")
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(14, 12, 14, 12)
        detail_layout.setSpacing(8)
        head = QHBoxLayout()
        self.detail_title = QLabel("选择一个任务查看详情")
        self.detail_title.setObjectName("SectionTitle")
        head.addWidget(self.detail_title, 1)
        self.detail_badge = StatusBadge(kind="neutral")
        head.addWidget(self.detail_badge)
        detail_layout.addLayout(head)
        self.detail_meta = QLabel("")
        self.detail_meta.setObjectName("Muted")
        self.detail_meta.setWordWrap(True)
        detail_layout.addWidget(self.detail_meta)
        self.detail_log = QTextBrowser()
        self.detail_log.setPlaceholderText("错误码、失败原因与阶段信息")
        detail_layout.addWidget(self.detail_log, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.retry_button = QPushButton("重试")
        self.retry_button.clicked.connect(self.retry)
        actions.addWidget(self.retry_button)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.clicked.connect(self.cancel)
        actions.addWidget(self.cancel_button)
        copy_button = QPushButton("复制任务 ID")
        copy_button.clicked.connect(self._copy_id)
        actions.addWidget(copy_button)
        log_button = QPushButton("打开日志目录")
        log_button.clicked.connect(lambda: open_local(str(self.services.config.app.log_dir)))
        actions.addWidget(log_button)
        detail_layout.addLayout(actions)
        layout.addWidget(detail, 1)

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
        layout.addLayout(page_row)
        self._set_detail_actions(False)
        self._start_poll()

    def _start_poll(self) -> None:
        self._stop_poll()
        if not self.auto_refresh.isChecked():
            return
        self.poll_worker = TaskPollWorker(
            self.services,
            self.status_combo.currentData(),
            self.page,
            self.page_size,
            self.auto_interval,
            self,
        )
        self.poll_worker.refreshed.connect(self._on_refreshed)
        self.poll_worker.failed.connect(lambda message: None)
        self.poll_worker.start()

    def _stop_poll(self) -> None:
        if self.poll_worker is not None:
            self.poll_worker.stop()
            self.poll_worker.wait(500)
            self.poll_worker = None

    def _toggle_auto(self, enabled: bool) -> None:
        if enabled:
            self._start_poll()
        else:
            self._stop_poll()

    def _on_filter_changed(self, _index: int) -> None:
        self.page = 1
        self.refresh()
        self._start_poll()

    def refresh(self) -> None:
        try:
            items, total = self.services.tasks.list(
                self.status_combo.currentData(), self.page, self.page_size
            )
        except Exception as exc:  # noqa: BLE001
            warning(self, "任务加载失败", str(exc))
            return
        self._on_refreshed((items, total))

    def _on_refreshed(self, payload) -> None:
        items, total = payload
        self.total = total
        pages = max(1, (total + self.page_size - 1) // self.page_size)
        if self.page > pages:
            self.page = pages
            self.refresh()
            return
        self.page_label.setText(f"第 {self.page} / {pages} 页 · 共 {total} 个任务")
        self.prev_button.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        selected = self.selected_id
        self.table.blockSignals(True)
        self.table.setRowCount(len(items))
        for row, task in enumerate(items):
            self.table.setItem(row, 0, table_item(task.short_id, task.id))
            self.table.setItem(row, 1, table_item(task.source_url))
            self.table.setItem(row, 2, table_item(task.mode))
            self.table.setItem(row, 3, table_item(task.status_label))
            self.table.setItem(row, 4, table_item(task.stage))
            self.table.setItem(row, 5, table_item(task.created_at[:16]))
            self.table.setItem(row, 6, table_item(task.error_code or ""))
        self.table.resizeColumnsToContents()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column in (0, 2, 3, 4, 5, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setStretchLastSection(False)
        self.table.blockSignals(False)
        if items:
            for row, task in enumerate(items):
                if task.id == selected:
                    self.table.selectRow(row)
                    return
            self.table.selectRow(0)
        else:
            self.detail_title.setText("当前没有任务")
            self.detail_meta.setText("")
            self.detail_log.clear()
            self._set_detail_actions(False)

    def _on_selection(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        item = self.table.item(row, 0)
        if not item:
            return
        task_id = str(item.data(Qt.UserRole))
        self.selected_id = task_id
        task = self.services.context.db.get_task(task_id)
        if not task:
            return
        task_item = TaskItem.from_task(task)
        self.detail_title.setText(f"任务 {task_item.short_id}")
        self.detail_badge.set_status(task_item.status, task_item.status_label)
        self.detail_meta.setText(
            f"链接：{task_item.source_url}\n"
            f"模式：{task_item.mode}　阶段：{task_item.stage}\n"
            f"创建：{task_item.created_at}　更新：{task_item.updated_at}"
        )
        lines = []
        if task_item.error_code:
            lines.append(f"错误码：{task_item.error_code}")
        if task_item.message:
            lines.append(f"信息：{task_item.message}")
        if not lines:
            lines.append("暂无错误信息。")
        self.detail_log.setPlainText("\n".join(lines))
        self._set_detail_actions(True)
        self.cancel_button.setEnabled(task_item.status == "queued")
        self.retry_button.setEnabled(task_item.status in ("failed", "canceled", "succeeded"))

    def _set_detail_actions(self, enabled: bool) -> None:
        self.retry_button.setEnabled(enabled)
        self.cancel_button.setEnabled(enabled)

    def select_task(self, task_id: str) -> None:
        self.selected_id = task_id
        found = self._select_visible(task_id)
        if found:
            return
        # 当前筛选/分页看不到时，切回“全部”第一页再选一次。
        self.status_combo.blockSignals(True)
        self.status_combo.setCurrentIndex(0)
        self.status_combo.blockSignals(False)
        self.page = 1
        self.refresh()
        self._start_poll()
        self._select_visible(task_id)

    def _select_visible(self, task_id: str) -> bool:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and str(item.data(Qt.UserRole)) == task_id:
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                return True
        return False

    def _prev_page(self) -> None:
        if self.page > 1:
            self.page -= 1
            self.refresh()

    def _next_page(self) -> None:
        self.page += 1
        self.refresh()

    def retry(self) -> None:
        if not self.selected_id:
            return
        try:
            new_id = self.services.tasks.retry(self.selected_id)
            info(self, "已重试", f"已创建新任务：{new_id[:8]}")
            self.selected_id = new_id
            self.refresh()
        except Exception as exc:  # noqa: BLE001
            warning(self, "重试失败", str(exc))

    def cancel(self) -> None:
        if not self.selected_id:
            return
        if not confirm(self, "取消任务", "确定取消这个排队任务？"):
            return
        if self.services.tasks.cancel(self.selected_id):
            info(self, "已取消", "排队任务已取消，worker 不会再处理。")
            self.refresh()
        else:
            warning(self, "无法取消", "只有排队中的队列任务可以取消；同步任务请等待完成。")

    def _copy_id(self) -> None:
        if not self.selected_id:
            return
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.selected_id)
        info(self, "已复制", self.selected_id)

    def run_once(self) -> None:
        if self.function_worker and self.function_worker.isRunning():
            return
        self.run_button.setEnabled(False)
        self.function_worker = FunctionWorker(self.services.tasks.run_worker_once, self)
        self.function_worker.succeeded.connect(self._on_run_done)
        self.function_worker.failed.connect(self._on_run_failed)
        self.function_worker.start()

    def _on_run_done(self, result) -> None:
        self.run_button.setEnabled(True)
        worked = bool(result.get("worked")) if isinstance(result, dict) else False
        info(self, "处理完成", "已处理一个排队任务。" if worked else "当前没有排队任务。")
        self.refresh()

    def _on_run_failed(self, message: str) -> None:
        self.run_button.setEnabled(True)
        warning(self, "处理失败", message)

    def shutdown(self) -> None:
        self._stop_poll()
