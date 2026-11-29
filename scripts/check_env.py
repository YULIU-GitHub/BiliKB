#!/usr/bin/env python
"""环境自检：只报告“是否设置”，绝不打印凭证值。

用法：
    .venv\\Scripts\\python.exe scripts\\check_env.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bilikb.cli import cmd_env_check  # noqa: E402
from bilikb.config import load_config  # noqa: E402
from bilikb.utils import ensure_utf8_console  # noqa: E402


def main() -> int:
    ensure_utf8_console()
    config = load_config()
    return cmd_env_check(config)


if __name__ == "__main__":
    raise SystemExit(main())
