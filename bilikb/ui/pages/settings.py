"""设置页：环境状态、配置编辑、目录、安全扫描、微信测试、关于。"""

from __future__ import annotations

import platform
import sys
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ... import __version__
from ..workers import FunctionWorker
from .common import confirm, error, info, open_local, page_header, warning

GREEN = "#12B76A"
GRAY = "#98A2B3"


class SettingsPage(QWidget):
    env_changed = Signal()
    config_saved = Signal()

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.scan_worker = None
        self.wechat_worker = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 22, 26, 22)
        outer.setSpacing(12)
        outer.addWidget(page_header("设置", "查看环境变量状态、编辑配置、执行诊断与安全扫描。"))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        # ------------------------------------------------------------- env
        env_group = QGroupBox("环境变量状态（只显示是否设置，不显示值）")
        env_layout = QVBoxLayout(env_group)
        self.env_labels = {}
        for key, label in (
            ("DASHSCOPE_API_KEY", "DASHSCOPE_API_KEY"),
            ("WORKSPACE_ID", "WORKSPACE_ID"),
            ("DSH_IM_BOT_ID", "DSH_IM_BOT_ID"),
            ("DSH_IM_TARGET_ID", "DSH_IM_TARGET_ID"),
        ):
            row = QHBoxLayout()
            row.addWidget(QLabel(label), 1)
            value = QLabel("未设置")
            value.setAlignment(Qt.AlignRight)
            row.addWidget(value)
            env_layout.addLayout(row)
            self.env_labels[key] = value
        self.wechat_label = QLabel("微信通道：未知")
        self.wechat_label.setObjectName("Muted")
        env_layout.addWidget(self.wechat_label)
        env_actions = QHBoxLayout()
        env_actions.addStretch(1)
        refresh_env = QPushButton("重新检测")
        refresh_env.clicked.connect(self.refresh_env)
        env_actions.addWidget(refresh_env)
        env_layout.addLayout(env_actions)
        hint = QLabel("变量值不会显示；设置方法见 README 的 scripts/set_env.ps1。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        env_layout.addWidget(hint)
        layout.addWidget(env_group)

        # ---------------------------------------------------------- config
        config_group = QGroupBox("配置文件")
        config_layout = QVBoxLayout(config_group)
        self.config_path_label = QLabel(str(services.config.path))
        self.config_path_label.setObjectName("Muted")
        self.config_path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        config_layout.addWidget(self.config_path_label)
        self.config_editor = QPlainTextEdit()
        self.config_editor.setMinimumHeight(260)
        self.config_editor.setPlainText(services.settings.get_config_text())
        config_layout.addWidget(self.config_editor)
        config_actions = QHBoxLayout()
        self.readonly_check = QCheckBox("只读")
        self.readonly_check.setChecked(False)
        self.readonly_check.toggled.connect(
            lambda checked: self.config_editor.setReadOnly(checked)
        )
        config_actions.addWidget(self.readonly_check)
        config_actions.addStretch(1)
        restore_button = QPushButton("恢复默认")
        restore_button.setObjectName("Danger")
        restore_button.clicked.connect(self.restore_default)
        config_actions.addWidget(restore_button)
        save_button = QPushButton("保存并校验")
        save_button.setObjectName("Primary")
        save_button.clicked.connect(self.save_config)
        config_actions.addWidget(save_button)
        config_layout.addLayout(config_actions)
        layout.addWidget(config_group)

        # ----------------------------------------------------------- paths
        paths_group = QGroupBox("数据与目录")
        paths_layout = QVBoxLayout(paths_group)
        self.path_rows = {}
        for label, path in services.settings.paths().items():
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            value = QLabel(path)
            value.setObjectName("Muted")
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row.addWidget(value, 1)
            button = QPushButton("打开目录")
            button.clicked.connect(lambda _checked=False, p=path: open_local(p))
            row.addWidget(button)
            paths_layout.addLayout(row)
            self.path_rows[label] = value
        data_actions = QHBoxLayout()
        data_actions.addStretch(1)
        clear_audio = QPushButton("清理音频文件")
        clear_audio.setObjectName("Danger")
        clear_audio.clicked.connect(self.clear_audio)
        data_actions.addWidget(clear_audio)
        rebuild = QPushButton("重建 FTS 索引")
        rebuild.clicked.connect(self.rebuild_fts)
        data_actions.addWidget(rebuild)
        paths_layout.addLayout(data_actions)
        layout.addWidget(paths_group)

        # -------------------------------------------------------- security
        security_group = QGroupBox("安全与诊断")
        security_layout = QVBoxLayout(security_group)
        scan_actions = QHBoxLayout()
        self.scan_button = QPushButton("运行安全扫描")
        self.scan_button.setObjectName("Primary")
        self.scan_button.clicked.connect(self.run_scan)
        scan_actions.addWidget(self.scan_button)
        env_button = QPushButton("环境自检")
        env_button.clicked.connect(self.run_env_check)
        scan_actions.addWidget(env_button)
        scan_actions.addStretch(1)
        security_layout.addLayout(scan_actions)
        self.scan_output = QPlainTextEdit()
        self.scan_output.setReadOnly(True)
        self.scan_output.setMaximumHeight(150)
        self.scan_output.setPlaceholderText("安全扫描 / 环境自检结果会显示在这里（已脱敏）")
        security_layout.addWidget(self.scan_output)

        wechat_row = QHBoxLayout()
        self.wechat_input = QLineEdit()
        self.wechat_input.setText("哔知库通道测试：收到这条消息说明 DSH-IM 主动投递可用。")
        wechat_row.addWidget(self.wechat_input, 1)
        self.wechat_button = QPushButton("发送测试消息")
        self.wechat_button.clicked.connect(self.test_wechat)
        wechat_row.addWidget(self.wechat_button)
        security_layout.addLayout(wechat_row)
        self.wechat_result = QLabel("")
        self.wechat_result.setObjectName("Muted")
        security_layout.addWidget(self.wechat_result)
        layout.addWidget(security_group)

        # ----------------------------------------------------------- about
        about_group = QGroupBox("关于")
        about_layout = QVBoxLayout(about_group)
        deps = self._dependency_versions()
        about_text = QLabel(
            f"BiliKB Agent（哔知库） v{__version__}<br>"
            f"Python {platform.python_version()}　Qt/PySide6 {deps.get('PySide6', '未安装')}<br>"
            f"项目路径：{services.config.root}<br>"
            "微信入口仅通过 DSH-IM 官方接口，不实现非官方协议。"
        )
        about_text.setWordWrap(True)
        about_layout.addWidget(about_text)
        about_actions = QHBoxLayout()
        about_actions.addStretch(1)
        readme = QPushButton("打开 README")
        readme.clicked.connect(lambda: open_local(str(services.config.root / "README.md")))
        about_actions.addWidget(readme)
        demo = QPushButton("打开验收记录")
        demo.clicked.connect(lambda: open_local(str(services.config.root / "docs" / "DEMO.md")))
        about_actions.addWidget(demo)
        about_layout.addLayout(about_actions)
        layout.addWidget(about_group)
        layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        self.refresh_env()

    @staticmethod
    def _dependency_versions() -> dict:
        versions = {}
        for name in ("PySide6", "markdown", "yt-dlp", "dashscope", "jieba"):
            try:
                from importlib.metadata import version

                versions[name] = version(name)
            except Exception:  # noqa: BLE001
                versions[name] = "未安装"
        return versions

    def refresh_env(self) -> None:
        status = self.services.env.check()
        for key, label in self.env_labels.items():
            present = bool(status.get(key))
            label.setText("已设置" if present else "未设置")
            label.setStyleSheet(f"color: {GREEN if present else GRAY}; font-weight: 600;")
        wechat = self.services.wechat.status()
        if status.get("wechat_configured"):
            self.wechat_label.setText(f"微信通道：已配置主动投递（{wechat.get('base_url')}）")
        elif not status.get("wechat_enabled"):
            self.wechat_label.setText("微信通道：已关闭（wechat.enabled=false）")
        else:
            self.wechat_label.setText("微信通道：未配置主动投递目标")
        self.env_changed.emit()

    def save_config(self) -> None:
        result = self.services.settings.save_config_text(self.config_editor.toPlainText())
        if result.get("ok"):
            self.config_editor.setPlainText(self.services.settings.get_config_text())
            self.config_saved.emit()
            info(self, "保存成功", "配置已保存并通过校验。部分配置需要重启 UI 生效。")
        else:
            error(self, "配置校验失败", result.get("error") or "未知错误")

    def restore_default(self) -> None:
        if not confirm(
            self,
            "恢复默认配置",
            "将用 config.example.yaml 覆盖当前 config.yaml，确定继续？",
        ):
            return
        result = self.services.settings.restore_default()
        if result.get("ok"):
            self.config_editor.setPlainText(self.services.settings.get_config_text())
            self.config_saved.emit()
            info(self, "已恢复", "已恢复默认配置，请重启 UI 生效。")
        else:
            error(self, "恢复失败", result.get("error") or "未知错误")

    def clear_audio(self) -> None:
        if not confirm(
            self, "清理音频", "将删除音频目录下的所有文件，不会删除数据库。确定继续？"
        ):
            return
        result = self.services.settings.clear_audio()
        info(
            self,
            "清理完成",
            f"删除 {result.get('deleted', 0)} 个文件，释放 {result.get('freed_bytes', 0) / 1024 / 1024:.1f} MB。",
        )

    def rebuild_fts(self) -> None:
        try:
            count = self.services.settings.rebuild_fts()
            info(self, "重建完成", f"已重建 {count} 门课程的 FTS 索引。")
        except Exception as exc:  # noqa: BLE001
            error(self, "重建失败", str(exc))

    def run_scan(self) -> None:
        if self.scan_worker and self.scan_worker.isRunning():
            return
        self.scan_button.setEnabled(False)
        self.scan_output.setPlainText("正在扫描…")
        self.scan_worker = FunctionWorker(self.services.settings.security_scan, self)
        self.scan_worker.succeeded.connect(self._on_scan_done)
        self.scan_worker.failed.connect(self._on_scan_failed)
        self.scan_worker.start()

    def _on_scan_done(self, result) -> None:
        self.scan_button.setEnabled(True)
        self.scan_output.setPlainText(str(result.get("output") or ""))
        if result.get("ok"):
            info(self, "安全扫描", "未发现明文凭证。")
        else:
            warning(self, "安全扫描", "扫描发现可疑内容，请查看输出（不显示具体值）。")

    def _on_scan_failed(self, message: str) -> None:
        self.scan_button.setEnabled(True)
        self.scan_output.setPlainText(message)

    def run_env_check(self) -> None:
        status = self.services.settings.env_check()
        missing = status.get("missing_credentials") or []
        lines = [
            f"{key}：{'已设置' if status.get(key) else '未设置'}"
            for key in ("DASHSCOPE_API_KEY", "WORKSPACE_ID", "DSH_IM_BOT_ID", "DSH_IM_TARGET_ID")
        ]
        lines.append(f"数据库：{status.get('db_path')}")
        lines.append(f"微信：{'已配置' if status.get('wechat_configured') else '未配置'}")
        if missing:
            lines.append("缺少必要变量：" + "、".join(missing))
        self.scan_output.setPlainText("\n".join(lines))
        if missing:
            warning(self, "环境自检", "缺少必要环境变量：" + "、".join(missing))
        else:
            info(self, "环境自检", "必要环境变量已就绪。")

    def test_wechat(self) -> None:
        if self.wechat_worker and self.wechat_worker.isRunning():
            return
        text = self.wechat_input.text().strip()
        if not text:
            warning(self, "缺少内容", "请输入测试消息。")
            return
        self.wechat_button.setEnabled(False)
        self.wechat_result.setText("发送中…")
        self.wechat_worker = FunctionWorker(lambda: self.services.wechat.test(text), self)
        self.wechat_worker.succeeded.connect(self._on_wechat_done)
        self.wechat_worker.failed.connect(self._on_wechat_failed)
        self.wechat_worker.start()

    def _on_wechat_done(self, result) -> None:
        self.wechat_button.setEnabled(True)
        sent = bool(result.get("sent"))
        self.wechat_result.setText(
            f"{'已发送' if sent else '发送失败'}：{result.get('message') or result.get('code')}"
        )
        if not sent:
            warning(
                self,
                "微信测试",
                "未发送成功。请确认 DSH-IM 已添加投递目标，并设置 DSH_IM_BOT_ID / DSH_IM_TARGET_ID。",
            )

    def _on_wechat_failed(self, message: str) -> None:
        self.wechat_button.setEnabled(True)
        self.wechat_result.setText("发送失败：" + message)
