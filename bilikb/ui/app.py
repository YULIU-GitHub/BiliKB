"""QApplication 入口。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..config import ConfigError, load_config
from ..security import setup_logging
from ..ui_service import UiServices
from .main_window import MainWindow
from .theme import LIGHT_QSS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BiliKB 哔知库 PC 端")
    parser.add_argument("--config", default="", help="config.yaml 路径")
    args = parser.parse_args(argv)

    app = QApplication(sys.argv[:1])
    app.setApplicationName("BiliKB")
    app.setOrganizationName("BiliKB")
    if sys.platform == "win32":
        try:
            import ctypes

            # 让任务栏把 BiliKB 当作独立应用，避免沿用 pythonw 的旧图标缓存。
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BiliKB.Agent.Desktop")
        except Exception:  # pragma: no cover - 非 Windows shell
            pass
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(LIGHT_QSS)
    assets = Path(__file__).resolve().parents[2] / "assets"
    for icon_name in ("shell32-blocks.ico", "shell32-blocks.png", "bilikb-icon.png"):
        icon_path = assets / icon_name
        if icon_path.exists():
            app.setWindowIcon(QIcon(str(icon_path)))
            break

    try:
        config = load_config(Path(args.config) if args.config else None)
    except ConfigError as exc:
        QMessageBox.critical(None, "配置错误", str(exc))
        return 2

    logger = setup_logging(config.app.log_dir, config.app.log_level, console=False)
    try:
        services = UiServices(config, logger=logger)
    except Exception as exc:  # noqa: BLE001
        QMessageBox.critical(None, "启动失败", str(exc))
        return 3

    window = MainWindow(services)
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
