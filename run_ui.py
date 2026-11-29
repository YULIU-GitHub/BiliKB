"""BiliKB PC 端 UI 启动脚本。

pythonw.exe 没有控制台，因此这里把启动异常写入 data/ui-startup-error.log，
并弹出一个 Windows MessageBox，避免双击后“毫无反应”。
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path


def _root() -> Path:
    return Path(__file__).resolve().parent


def _report_startup_error(exc: BaseException) -> None:
    root = _root()
    detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    message = (
        "BiliKB UI 启动失败。\n\n"
        f"{type(exc).__name__}: {exc}\n\n"
        f"详细信息已写入：{root / 'data' / 'ui-startup-error.log'}"
    )
    try:
        log_dir = root / "data"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "ui-startup-error.log").write_text(detail, encoding="utf-8")
    except OSError:
        pass
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "BiliKB 启动失败", 0x10)
    except Exception:  # pragma: no cover - 非 Windows 或 ctypes 不可用
        print(message, file=sys.stderr)


def main() -> int:
    from bilikb.ui.app import main as app_main

    return app_main()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001
        _report_startup_error(exc)
        raise SystemExit(1)
