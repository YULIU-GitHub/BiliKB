"""问答页：聊天式提问、Markdown、引用卡片、时间戳。"""

from __future__ import annotations

import re

import markdown
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...ui_service import Citation, QaAnswer
from ..widgets.citation_card import CitationCard
from ..workers import AskWorker
from .common import open_external, page_header, warning


class MessageBubble(QFrame):
    open_course = Signal(str)

    def __init__(self, role: str, text: str = "", parent=None):
        super().__init__(parent)
        self.role = role
        self.setObjectName("Card")
        self.setMaximumWidth(760)
        if role == "assistant":
            self.setMinimumWidth(520)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(14, 11, 14, 11)
        self.layout.setSpacing(6)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse
        )
        self.label.setOpenExternalLinks(False)
        self.label.linkActivated.connect(self._open_link)
        self._citation_url = ""
        self.layout.addWidget(self.label)
        self.citations_layout = QVBoxLayout()
        self.citations_layout.setSpacing(6)
        self.layout.addLayout(self.citations_layout)
        if role == "user":
            self.setStyleSheet(
                "QFrame#Card { background:#EFF4FF; border:1px solid #D1E0FF; border-radius:12px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame#Card { background:#FFFFFF; border:1px solid #E4E7EC; border-radius:12px; }"
            )
        self.set_text(text)

    def set_text(self, text: str) -> None:
        if self.role == "user":
            self.label.setTextFormat(Qt.PlainText)
            self.label.setText(text)
        else:
            self.label.setTextFormat(Qt.RichText)
            self.label.setText(render_markdown(text))

    def add_citation(self, citation: Citation) -> None:
        if not self._citation_url:
            self._citation_url = citation.url
        card = CitationCard(citation)
        card.open_course.connect(self.open_course.emit)
        card.open_url.connect(open_external)
        self.citations_layout.addWidget(card)

    def _open_link(self, href: str) -> None:
        if href.startswith("ts:") and self._citation_url:
            from ..widgets.citation_card import timestamp_to_seconds

            seconds = timestamp_to_seconds(href[3:])
            separator = "&" if "?" in self._citation_url else "?"
            open_external(f"{self._citation_url}{separator}t={seconds}")
        elif href.startswith("http"):
            open_external(href)

    def clear_citations(self) -> None:
        while self.citations_layout.count():
            item = self.citations_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()


def render_markdown(text: str) -> str:
    body = markdown.markdown(
        text or "", extensions=["fenced_code", "tables", "nl2br"]
    )
    body = re.sub(
        r"(\[\d{1,2}:\d{2}(?::\d{2})?\])",
        r'<a href="ts:\1" style="color:#2E90FA;text-decoration:none;">\1</a>',
        body,
    )
    return (
        "<div style='font-size:13px; line-height:1.65; color:#101828;'>"
        + body
        + "</div>"
    )


class QaPage(QWidget):
    open_course_requested = Signal(str)

    def __init__(self, services, parent=None):
        super().__init__(parent)
        self.services = services
        self.worker = None
        self.pending_bubble = None
        self._pending_citations = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(12)
        layout.addWidget(
            page_header(
                "问答",
                "基于已入库课程回答“我学过什么”；回答带课程标题、BV 号与时间戳。",
            )
        )

        toolbar = QHBoxLayout()
        self.user_combo = QComboBox()
        self.user_combo.addItem("PC 端（user_id=pc）", "pc")
        self.user_combo.addItem("微信端（user_id=wechat）", "wechat")
        toolbar.addWidget(QLabel("用户标识"))
        toolbar.addWidget(self.user_combo)
        self.use_llm = QCheckBox("调用 LLM（关闭则仅本地检索）")
        self.use_llm.setChecked(True)
        toolbar.addWidget(self.use_llm)
        toolbar.addStretch(1)
        clear_button = QPushButton("清空会话")
        clear_button.clicked.connect(self.clear_conversation)
        toolbar.addWidget(clear_button)
        layout.addLayout(toolbar)

        content = QHBoxLayout()
        content.setSpacing(12)
        history_box = QFrame()
        history_box.setObjectName("Card")
        history_layout = QVBoxLayout(history_box)
        history_layout.setContentsMargins(10, 10, 10, 10)
        history_title = QLabel("历史记录")
        history_title.setObjectName("SectionTitle")
        history_layout.addWidget(history_title)
        self.history_list = QListWidget()
        self.history_list.setMinimumWidth(240)
        self.history_list.setWordWrap(True)
        self.history_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.history_list.setTextElideMode(Qt.ElideRight)
        self.history_list.itemClicked.connect(self._use_history)
        history_layout.addWidget(self.history_list, 1)
        content.addWidget(history_box)

        chat_box = QFrame()
        chat_box.setObjectName("Card")
        chat_layout = QVBoxLayout(chat_box)
        chat_layout.setContentsMargins(12, 12, 12, 12)
        chat_layout.setSpacing(8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background:#FFFFFF; }")
        self.chat_content = QWidget()
        self.chat_content.setStyleSheet("background:#FFFFFF;")
        self.chat_layout = QVBoxLayout(self.chat_content)
        self.chat_layout.setContentsMargins(4, 4, 4, 4)
        self.chat_layout.setSpacing(10)
        self.chat_layout.addStretch(1)
        self.scroll.setWidget(self.chat_content)
        chat_layout.addWidget(self.scroll, 1)

        input_row = QHBoxLayout()
        self.input = QTextEdit()
        self.input.setPlaceholderText("输入问题，Ctrl+Enter 发送…")
        self.input.setFixedHeight(82)
        input_row.addWidget(self.input, 1)
        self.send_button = QPushButton("发送")
        self.send_button.setObjectName("Primary")
        self.send_button.setMinimumWidth(90)
        self.send_button.clicked.connect(self.send)
        input_row.addWidget(self.send_button)
        chat_layout.addLayout(input_row)
        content.addWidget(chat_box, 1)
        layout.addLayout(content, 1)

        from PySide6.QtGui import QShortcut

        self._send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.input)
        self._send_shortcut.activated.connect(self.send)
        self._welcome()

    def _welcome(self) -> None:
        bubble = MessageBubble(
            "assistant",
            "你好，我是哔知库。你可以问“我学过什么关于行列式的性质的内容？”，"
            "我会只根据已入库课程回答，并给出处。",
        )
        self._append_bubble(bubble, "assistant")

    def _append_bubble(self, bubble: MessageBubble, role: str) -> None:
        row = QHBoxLayout()
        if role == "user":
            row.addStretch(1)
            row.addWidget(bubble)
        else:
            row.addWidget(bubble)
            row.addStretch(1)
        self.chat_layout.insertLayout(self.chat_layout.count() - 1, row)
        QTimer_scroll = getattr(self, "_scroll_bottom", None)
        if QTimer_scroll:
            QTimer_scroll()

    def _scroll_bottom(self) -> None:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(20, lambda: self.scroll.verticalScrollBar().setValue(
            self.scroll.verticalScrollBar().maximum()
        ))

    def send(self) -> None:
        question = self.input.toPlainText().strip()
        if not question:
            return
        if self.worker and self.worker.isRunning():
            return
        use_llm = self.use_llm.isChecked()
        if use_llm and not self.services.context.has_credentials:
            warning(
                self,
                "缺少凭证",
                "未设置 DASHSCOPE_API_KEY / WORKSPACE_ID，本次将仅使用本地检索。",
            )
            use_llm = False
        self.input.clear()
        user_bubble = MessageBubble("user", question)
        self._append_bubble(user_bubble, "user")
        self.pending_bubble = MessageBubble("assistant", "思考中…")
        self.pending_bubble.open_course.connect(self.open_course_requested.emit)
        self._append_bubble(self.pending_bubble, "assistant")
        self.send_button.setEnabled(False)
        self.worker = AskWorker(
            self.services, question, self.user_combo.currentData(), use_llm, self
        )
        self.worker.done.connect(self._on_answer)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_answer(self, answer: QaAnswer) -> None:
        if self.pending_bubble is None:
            return
        self.pending_bubble.set_text(answer.answer_text)
        self.pending_bubble.clear_citations()
        for citation in answer.citations:
            self.pending_bubble.add_citation(citation)
        self.pending_bubble = None
        self.send_button.setEnabled(True)
        self._scroll_bottom()
        self.refresh_history()

    def _on_failed(self, message: str) -> None:
        if self.pending_bubble is not None:
            self.pending_bubble.set_text(f"回答失败：{message}")
            self.pending_bubble = None
        self.send_button.setEnabled(True)

    def refresh_history(self) -> None:
        try:
            records = self.services.qa.history(50)
        except Exception:  # noqa: BLE001
            return
        self.history_list.clear()
        for record in records:
            item = QListWidgetItem(f"{record.created_at[5:16]}  {record.question[:28]}")
            item.setData(Qt.UserRole, record.question)
            item.setToolTip(record.question)
            self.history_list.addItem(item)

    def _use_history(self, item: QListWidgetItem) -> None:
        question = str(item.data(Qt.UserRole) or "")
        if question:
            self.input.setPlainText(question)
            self.input.setFocus()

    def clear_conversation(self) -> None:
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            layout = item.layout()
            if layout:
                while layout.count():
                    child = layout.takeAt(0)
                    widget = child.widget()
                    if widget:
                        widget.deleteLater()
                layout.deleteLater()
        self._welcome()
