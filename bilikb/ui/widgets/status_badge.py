"""状态徽章。"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel

from ..theme import COLORS

_STYLES = {
    "official": (COLORS["green_bg"], COLORS["green"], "官方字幕"),
    "ai": (COLORS["blue_bg"], COLORS["blue"], "AI 字幕"),
    "paraformer": (COLORS["orange_bg"], COLORS["orange"], "Paraformer"),
    "subtitle": (COLORS["green_bg"], COLORS["green"], "字幕"),
    "queued": (COLORS["gray_bg"], COLORS["muted"], "排队中"),
    "running": (COLORS["blue_bg"], COLORS["blue"], "运行中"),
    "succeeded": (COLORS["green_bg"], COLORS["green"], "成功"),
    "failed": (COLORS["red_bg"], COLORS["red"], "失败"),
    "canceled": (COLORS["gray_bg"], COLORS["muted"], "已取消"),
    "login_required": (COLORS["orange_bg"], COLORS["orange"], "需登录 cookies"),
    "none": (COLORS["gray_bg"], COLORS["muted"], "无字幕"),
    "unknown": (COLORS["gray_bg"], COLORS["muted"], "未知"),
    "neutral": (COLORS["gray_bg"], COLORS["muted"], ""),
}


class StatusBadge(QLabel):
    def __init__(self, text: str = "", kind: str = "neutral", parent=None):
        super().__init__(text, parent)
        self.setAlignment(self.alignment())
        self.set_status(kind, text)

    def set_status(self, kind: str, text: str | None = None) -> None:
        background, foreground, default = _STYLES.get(kind, _STYLES["neutral"])
        self.setText(text if text is not None else default)
        self.setStyleSheet(
            f"QLabel {{ background: {background}; color: {foreground}; "
            f"border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 600; }}"
        )
