"""入库进度面板。"""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout

from .log_panel import LogPanel

STAGE_LABELS = {
    "parse": "解析链接",
    "meta": "获取元数据",
    "probe_subtitle": "检测字幕",
    "subtitle": "获取字幕 / 下载音频",
    "audio": "下载音频",
    "asr": "百炼临时上传 / Paraformer 转写",
    "summary": "LLM 生成简介与大纲",
    "done": "写入数据库",
    "stopped": "已停止等待",
}


class ProgressPanel(QFrame):
    def __init__(self, log_dir: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(7)

        top = QHBoxLayout()
        self.stage_label = QLabel("等待开始")
        self.stage_label.setObjectName("CardTitle")
        top.addWidget(self.stage_label, 1)
        self.page_label = QLabel("")
        self.page_label.setObjectName("Muted")
        top.addWidget(self.page_label)
        layout.addLayout(top)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)

        self.message_label = QLabel("")
        self.message_label.setObjectName("Muted")
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)

        self.log_panel = LogPanel(log_dir)
        layout.addWidget(self.log_panel, 1)

    def reset(self) -> None:
        self.stage_label.setText("等待开始")
        self.page_label.setText("")
        self.message_label.setText("")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.log_panel.clear()

    def start_busy(self) -> None:
        self.progress.setRange(0, 0)
        self.stage_label.setText("处理中…")
        self.page_label.setText("")
        self.message_label.setText("")

    def update_event(self, event: dict) -> None:
        stage = str(event.get("stage") or "")
        self.stage_label.setText(STAGE_LABELS.get(stage, stage or "处理中"))
        message = str(event.get("message") or "")
        self.message_label.setText(message)
        current = int(event.get("current_page") or 0)
        total = int(event.get("total_pages") or 0)
        if current and total:
            self.page_label.setText(f"P{current}/{total}")
        percent = event.get("percent")
        if percent is not None:
            self.progress.setRange(0, 100)
            self.progress.setValue(max(0, min(100, int(percent))))
        elif total and current:
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        if message:
            self.log_panel.append(message)

    def finish(self, ok: bool, text: str = "") -> None:
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if ok else 0)
        self.stage_label.setText("完成" if ok else "失败")
        if text:
            self.message_label.setText(text)
            self.log_panel.append(text)
