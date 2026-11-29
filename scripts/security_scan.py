#!/usr/bin/env python
"""凭证泄漏扫描：仓库 / 配置 / 日志中不得出现明文 API Key 或 Workspace ID。

默认跳过 tests/（其中只有故意构造的假值），并扫描 data/logs 与通知 outbox。
发现任何命中时只输出“文件:行号 [模式]”，绝不回显命中的值。

用法：
    .venv\\Scripts\\python.exe scripts\\security_scan.py
    .venv\\Scripts\\python.exe scripts\\security_scan.py --include-tests
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bilikb.config import load_config  # noqa: E402
from bilikb.errors import ConfigError  # noqa: E402
from bilikb.security import SECRET_PATTERNS, get_env  # noqa: E402

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "audio",
    "exports",
    "smoke",
}
TEXT_SUFFIXES = {
    ".py",
    ".yaml",
    ".yml",
    ".md",
    ".txt",
    ".json",
    ".jsonl",
    ".log",
    ".ini",
    ".toml",
    ".ps1",
    ".bat",
    ".cmd",
    ".cfg",
    ".example",
}
BINARY_SUFFIXES = {".db", ".db-wal", ".db-shm", ".m4a", ".mp3", ".wav", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".zip"}


def iter_files(include_tests: bool):
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not include_tests and "tests" in path.parts:
            continue
        # cookies / .env 本身就是凭证文件，不读取、不输出。
        if path.name.lower().startswith("cookies") or path.name.lower() in (".env", ".env.local"):
            continue
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in (".gitignore", ".env.example"):
            # 仍允许扫描没有后缀的脚本/配置
            if path.suffix:
                continue
        yield path


def main() -> int:
    parser = argparse.ArgumentParser(description="BiliKB 凭证泄漏扫描")
    parser.add_argument("--include-tests", action="store_true", help="同时扫描 tests/（会有假值误报）")
    args = parser.parse_args()

    findings = []
    exact_values = []
    for name in ("DASHSCOPE_API_KEY", "WORKSPACE_ID"):
        value = get_env(name)
        if value and len(value) >= 6:
            exact_values.append((name, value))

    scanned = 0
    for path in iter_files(args.include_tests):
        scanned += 1
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        relative = path.relative_to(ROOT)
        for name, value in exact_values:
            if value in text:
                findings.append((str(relative), 0, f"环境变量 {name} 的值"))
        for line_number, line in enumerate(text.splitlines(), start=1):
            for pattern_name, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append((str(relative), line_number, pattern_name))

    # 配置必须能被 load_config 读取（它会拒绝内联凭证）。
    try:
        load_config(ROOT / "config.yaml")
    except ConfigError as exc:
        findings.append(("config.yaml", 0, str(exc)))
    except Exception as exc:  # pragma: no cover
        findings.append(("config.yaml", 0, f"无法校验：{exc}"))

    # .gitignore 应覆盖数据与凭证文件。
    gitignore = ROOT / ".gitignore"
    if gitignore.exists():
        content = gitignore.read_text(encoding="utf-8", errors="ignore")
        for required in ("data/", "*.db", "cookies", ".env"):
            if required not in content:
                findings.append((".gitignore", 0, f"缺少忽略规则 {required}"))
    else:
        findings.append((".gitignore", 0, "文件不存在"))

    print(f"已扫描 {scanned} 个文本文件（跳过 .venv/.git/音频/数据库）。")
    if not findings:
        print("未发现明文凭证：配置、源码、文档、日志中均无 API Key / Workspace ID。")
        return 0
    print(f"发现 {len(findings)} 处可疑内容（不显示具体值）：")
    for path, line, pattern in findings[:50]:
        location = f"{path}:{line}" if line else path
        print(f"  - {location} [{pattern}]")
    if len(findings) > 50:
        print(f"  … 其余 {len(findings) - 50} 处省略")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
