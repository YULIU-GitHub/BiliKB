"""主窗口：左侧导航 + 页面栈 + 状态栏。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from .pages.dashboard import DashboardPage
from .pages.ingest import IngestPage
from .pages.library import LibraryPage
from .pages.qa import QaPage
from .pages.common import open_local
from .pages.settings import SettingsPage
from .pages.tasks import TasksPage
from .theme import COLORS

NAV_ITEMS = [
    ("dashboard", "◈  仪表盘"),
    ("ingest", "＋  入库"),
    ("library", "▤  课程库"),
    ("qa", "✎  问答"),
    ("tasks", "◷  任务中心"),
    ("settings", "⚙  设置"),
]


class MainWindow(QMainWindow):
    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self._close_when_idle = False
        self._force_close = False
        self.setWindowTitle("BiliKB · 哔知库")
        application = QApplication.instance()
        if application is not None:
            self.setWindowIcon(application.windowIcon())
        self.resize(1360, 860)
        self.setMinimumSize(1180, 720)

        root = QWidget()
        root.setObjectName("Root")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(222)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(18, 22, 18, 18)
        side_layout.setSpacing(7)
        logo = QLabel("哔知库")
        logo.setObjectName("Logo")
        side_layout.addWidget(logo)
        sub = QLabel("BiliKB Agent · 个人课程知识库")
        sub.setObjectName("LogoSub")
        sub.setWordWrap(True)
        side_layout.addWidget(sub)
        side_layout.addSpacing(20)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = {}
        for key, label in NAV_ITEMS:
            button = QPushButton(label)
            button.setObjectName("NavButton")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, name=key: self.switch_page(name))
            self.nav_group.addButton(button)
            self.nav_buttons[key] = button
            side_layout.addWidget(button)
        side_layout.addStretch(1)
        hint = QLabel("微信入口由 DSH-IM 提供\n电脑离线时手机端不可用")
        hint.setObjectName("SidebarHint")
        hint.setWordWrap(True)
        side_layout.addWidget(hint)
        version = QLabel(f"v{__version__}")
        version.setObjectName("SidebarHint")
        side_layout.addWidget(version)
        root_layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.dashboard = DashboardPage(services)
        self.ingest = IngestPage(services)
        self.library = LibraryPage(services)
        self.qa = QaPage(services)
        self.tasks = TasksPage(services)
        self.settings = SettingsPage(services)
        self.pages = {
            "dashboard": self.dashboard,
            "ingest": self.ingest,
            "library": self.library,
            "qa": self.qa,
            "tasks": self.tasks,
            "settings": self.settings,
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        root_layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self._build_status_bar()
        self._connect_signals()
        self._install_shortcuts()
        self.switch_page("dashboard")
        self.refresh_status()

    def _connect_signals(self) -> None:
        self.dashboard.navigate.connect(self.switch_page)
        self.dashboard.open_course.connect(self.open_course)
        self.dashboard.open_task.connect(self.open_task)
        self.ingest.open_course.connect(self.open_course)
        self.ingest.completed.connect(self._on_data_changed)
        self.library.open_ingest.connect(lambda: self.switch_page("ingest"))
        self.library.courses_changed.connect(self._on_data_changed)
        self.qa.open_course_requested.connect(self.open_course)
        self.settings.env_changed.connect(self.refresh_status)
        self.settings.config_saved.connect(self.refresh_status)

    def _install_shortcuts(self) -> None:
        self._shortcuts = []
        for sequence, callback in (
            ("Ctrl+N", self._focus_ingest),
            ("Ctrl+F", self._focus_library_search),
            ("F5", self._refresh_current),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def _focus_ingest(self) -> None:
        self.switch_page("ingest")
        self.ingest.url_input.setFocus()

    def _focus_library_search(self) -> None:
        self.switch_page("library")
        self.library.search_input.setFocus()

    def _refresh_current(self) -> None:
        page = self.stack.currentWidget()
        refresh = getattr(page, "refresh", None)
        if callable(refresh):
            refresh()

    def _build_status_bar(self) -> None:
        bar = QStatusBar()
        self.setStatusBar(bar)
        self.env_status_label = QLabel("环境检查中…")
        bar.addWidget(self.env_status_label)
        self.wechat_status_label = QLabel("")
        bar.addWidget(self.wechat_status_label)
        self.task_status_label = QLabel("")
        bar.addWidget(self.task_status_label)
        bar.addPermanentWidget(QLabel(f"v{__version__}"))
        self.db_button = QPushButton("数据库")
        self.db_button.setFlat(True)
        self.db_button.setCursor(Qt.PointingHandCursor)
        self.db_button.setToolTip(str(self.services.config.app.db_path))
        self.db_button.clicked.connect(
            lambda: open_local(str(self.services.config.app.db_path.parent))
        )
        bar.addPermanentWidget(self.db_button)

    def refresh_status(self) -> None:
        try:
            status = self.services.env.check()
            api_ok = bool(status.get("DASHSCOPE_API_KEY"))
            ws_ok = bool(status.get("WORKSPACE_ID"))
            color = COLORS["green"] if api_ok and ws_ok else COLORS["orange"]
            self.env_status_label.setText(
                f"● 凭证 {'就绪' if api_ok and ws_ok else '未就绪'}　"
                f"API Key {'✓' if api_ok else '—'}  Workspace {'✓' if ws_ok else '—'}"
            )
            self.env_status_label.setStyleSheet(f"color:{color};")
            wechat = self.services.wechat.status()
            if status.get("wechat_configured"):
                self.wechat_status_label.setText("● 微信通道 已配置")
                self.wechat_status_label.setStyleSheet(f"color:{COLORS['green']};")
            elif not status.get("wechat_enabled"):
                self.wechat_status_label.setText("● 微信通道 已关闭")
                self.wechat_status_label.setStyleSheet(f"color:{COLORS['muted']};")
            else:
                self.wechat_status_label.setText("● 微信通道 未配置")
                self.wechat_status_label.setStyleSheet(f"color:{COLORS['orange']};")
            counts = self.services.context.db.task_counts()
            active = counts.get("queued", 0) + counts.get("running", 0)
            self.task_status_label.setText(f"后台任务：{active}")
            self.db_button.setToolTip(str(self.services.config.app.db_path))
        except Exception:  # noqa: BLE001
            self.env_status_label.setText("● 状态读取失败")

    def switch_page(self, key: str) -> None:
        page = self.pages.get(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        button = self.nav_buttons.get(key)
        if button:
            button.setChecked(True)
        if key == "dashboard":
            page.refresh()
        elif key == "library":
            if page.table.rowCount() == 0:
                page.refresh()
        elif key == "qa":
            page.refresh_history()
        elif key == "tasks":
            page.refresh()
        elif key == "settings":
            page.refresh_env()
        self.refresh_status()

    def open_course(self, course_id: str) -> None:
        if not course_id:
            return
        self.switch_page("library")
        self.library.show_course(course_id)

    def open_task(self, task_id: str) -> None:
        if not task_id:
            return
        self.switch_page("tasks")
        self.tasks.select_task(task_id)

    def _on_data_changed(self) -> None:
        self.refresh_status()
        self.dashboard.refresh()
        self.library.refresh()

    def closeEvent(self, event: QCloseEvent) -> None:
        worker = self.ingest.ingest_worker
        if worker is not None and worker.isRunning() and not self._force_close:
            box = QMessageBox(self)
            box.setWindowTitle("任务仍在运行")
            box.setText(
                "当前入库任务仍在后台运行。\n\n"
                "可以等待完成后再退出；强制退出会结束当前 UI 进程，正在进行的任务可能中断。"
            )
            wait_button = box.addButton("等待完成", QMessageBox.ButtonRole.AcceptRole)
            force_button = box.addButton("强制退出", QMessageBox.ButtonRole.DestructiveRole)
            cancel_button = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() == wait_button:
                self._close_when_idle = True
                worker.finished.connect(self._close_after_worker)
                event.ignore()
                return
            if box.clickedButton() == force_button:
                self._force_close = True
                self.tasks.shutdown()
                event.accept()
                return
            event.ignore()
            return
        self.tasks.shutdown()
        event.accept()

    def _close_after_worker(self) -> None:
        if self._close_when_idle:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, self.close)
