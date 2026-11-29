"""主题与全局样式。"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

COLORS = {
    "bg": "#F4F6FB",
    "card": "#FFFFFF",
    "sidebar": "#101828",
    "sidebar_hover": "#1D2939",
    "accent": "#2F6BFF",
    "accent_dark": "#1E4FD8",
    "text": "#101828",
    "muted": "#667085",
    "border": "#E4E7EC",
    "green": "#12B76A",
    "green_bg": "#ECFDF3",
    "blue": "#2E90FA",
    "blue_bg": "#EFF8FF",
    "orange": "#F79009",
    "orange_bg": "#FFFAEB",
    "red": "#F04438",
    "red_bg": "#FEF3F2",
    "gray_bg": "#F2F4F7",
}

LIGHT_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #101828;
}
QMainWindow, QWidget#Root {
    background: #F4F6FB;
}
QFrame#Sidebar {
    background: #101828;
    border: none;
}
QLabel#Logo {
    color: #FFFFFF;
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 1px;
}
QLabel#LogoSub {
    color: #98A2B3;
    font-size: 11px;
}
QPushButton#NavButton {
    color: #D0D5DD;
    background: transparent;
    border: none;
    border-radius: 9px;
    padding: 11px 14px;
    text-align: left;
    font-size: 14px;
}
QPushButton#NavButton:hover {
    background: #1D2939;
    color: #FFFFFF;
}
QPushButton#NavButton:checked {
    background: #2F6BFF;
    color: #FFFFFF;
    font-weight: 600;
}
QLabel#SidebarHint {
    color: #667085;
    font-size: 11px;
}
QLabel#PageTitle {
    font-size: 24px;
    font-weight: 700;
    color: #101828;
}
QLabel#PageSubtitle {
    color: #667085;
    font-size: 13px;
}
QFrame#Card, QWidget#Card {
    background: #FFFFFF;
    border: 1px solid #E4E7EC;
    border-radius: 12px;
}
QFrame#StatCard {
    background: #FFFFFF;
    border: 1px solid #E4E7EC;
    border-radius: 12px;
}
QLabel#StatNumber {
    font-size: 28px;
    font-weight: 700;
    color: #101828;
}
QLabel#StatLabel {
    color: #667085;
    font-size: 12px;
}
QLabel#CardTitle {
    font-size: 15px;
    font-weight: 600;
}
QLabel#Muted {
    color: #667085;
}
QLabel#SectionTitle {
    font-size: 16px;
    font-weight: 600;
}
QPushButton {
    background: #FFFFFF;
    border: 1px solid #D0D5DD;
    border-radius: 8px;
    padding: 8px 14px;
    color: #344054;
}
QPushButton:hover {
    background: #F9FAFB;
    border-color: #98A2B3;
}
QPushButton:pressed {
    background: #F2F4F7;
}
QPushButton:disabled {
    color: #98A2B3;
    background: #F9FAFB;
    border-color: #E4E7EC;
}
QPushButton#Primary {
    background: #2F6BFF;
    border: 1px solid #2F6BFF;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#Primary:hover {
    background: #1E4FD8;
    border-color: #1E4FD8;
}
QPushButton#Danger {
    color: #F04438;
    border-color: #FDA29B;
    background: #FFFFFF;
}
QPushButton#Danger:hover {
    background: #FEF3F2;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox {
    background: #FFFFFF;
    border: 1px solid #D0D5DD;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #2F6BFF;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border-color: #2F6BFF;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QTableWidget, QTreeWidget, QListWidget {
    background: #FFFFFF;
    border: 1px solid #E4E7EC;
    border-radius: 10px;
    gridline-color: #F2F4F7;
    selection-background-color: #EFF4FF;
    selection-color: #101828;
    alternate-background-color: #FAFBFC;
}
QTableWidget::item, QTreeWidget::item, QListWidget::item {
    padding: 6px 8px;
}
QHeaderView::section {
    background: #F9FAFB;
    color: #667085;
    border: none;
    border-bottom: 1px solid #E4E7EC;
    padding: 8px;
    font-weight: 600;
}
QTabWidget::pane {
    border: 1px solid #E4E7EC;
    border-radius: 10px;
    background: #FFFFFF;
}
QTabBar::tab {
    background: transparent;
    color: #667085;
    padding: 9px 16px;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:selected {
    color: #2F6BFF;
    border-bottom: 2px solid #2F6BFF;
    font-weight: 600;
}
QGroupBox {
    background: #FFFFFF;
    border: 1px solid #E4E7EC;
    border-radius: 12px;
    margin-top: 12px;
    padding: 14px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 4px;
    color: #344054;
}
QProgressBar {
    background: #F2F4F7;
    border: none;
    border-radius: 5px;
    height: 8px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background: #2F6BFF;
    border-radius: 5px;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #D0D5DD;
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: #98A2B3;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QStatusBar {
    background: #FFFFFF;
    border-top: 1px solid #E4E7EC;
}
QStatusBar QLabel {
    color: #667085;
    font-size: 11px;
    padding: 0 6px;
}
QToolTip {
    background: #101828;
    color: #FFFFFF;
    border: none;
    padding: 5px 8px;
}
QMessageBox {
    background: #FFFFFF;
}
QSplitter::handle {
    background: #F2F4F7;
    width: 2px;
}
/* 再次声明导航样式，确保不被通用 QPushButton 规则覆盖 */
QPushButton#NavButton {
    color: #D0D5DD;
    background: transparent;
    border: none;
    border-radius: 9px;
    padding: 11px 14px;
    text-align: left;
    font-size: 14px;
}
QPushButton#NavButton:hover {
    background: #1D2939;
    color: #FFFFFF;
}
QPushButton#NavButton:checked {
    background: #2F6BFF;
    color: #FFFFFF;
    font-weight: 600;
}
"""


def apply_theme(app: QApplication, name: str = "light") -> None:
    """当前版本提供浅色主题；name=dark 时保留扩展点。"""
    app.setStyleSheet(LIGHT_QSS)
