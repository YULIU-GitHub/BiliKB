"""凭证读取、脱敏与安全日志。

安全约束：
* 只从环境变量读取凭证；
* 任何日志 / 异常 / 终端输出都不得包含密钥或 Workspace ID 明文；
* 本模块的 ``__repr__`` / ``__str__`` 永远不返回真实值。
"""

from __future__ import annotations

import logging
import os
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .errors import MissingCredentialError

# 仅用于识别“看起来像凭证”的文本，不用于提取值。
SECRET_PATTERNS: Sequence[Tuple[str, re.Pattern]] = (
    ("dashscope-key", re.compile(r"sk-[A-Za-z0-9_\-]{16,}")),
    ("aliyun-access-key", re.compile(r"LTAI[A-Za-z0-9]{12,}")),
    ("bearer-token", re.compile(r"Bearer\s+[A-Za-z0-9._\-+/=]{12,}", re.IGNORECASE)),
    (
        "assigned-secret",
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?key(?:_id)?|secret|token|password)\b"
            r"\s*[:=]\s*['\"]?[A-Za-z0-9._\-+/=]{12,}"
        ),
    ),
    ("workspace-header", re.compile(r"X-DashScope-WorkSpace\s*:\s*[A-Za-z0-9_\-]{4,}", re.IGNORECASE)),
)


class SecretValue:
    """保存一个敏感值，但任何字符串化输出都只显示占位符。"""

    __slots__ = ("_value",)

    def __init__(self, value: str):
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __bool__(self) -> bool:
        return bool(self._value)

    def __len__(self) -> int:
        return len(self._value)

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "SecretValue(<redacted>)"

    __str__ = __repr__


class Redactor:
    """按“精确值 + 通用模式”双重脱敏。"""

    def __init__(self) -> None:
        self._values: List[str] = []

    def register(self, value: Optional[str], *, min_length: int = 6) -> None:
        if not value:
            return
        text = str(value)
        if len(text) < min_length:
            return
        if text not in self._values:
            self._values.append(text)
            self._values.sort(key=len, reverse=True)

    def register_many(self, values: Iterable[Optional[str]]) -> None:
        for value in values:
            self.register(value)

    def redact(self, text) -> str:
        if text is None:
            return ""
        result = str(text)
        for value in self._values:
            if value and value in result:
                result = result.replace(value, "***")
        for name, pattern in SECRET_PATTERNS:
            if name == "workspace-header":
                result = pattern.sub("X-DashScope-WorkSpace: ***", result)
            elif name == "bearer-token":
                result = pattern.sub("Bearer ***", result)
            else:
                result = pattern.sub(f"***<{name}>***", result)
        return result

    def redact_headers(self, headers: Optional[Dict[str, str]]) -> Dict[str, str]:
        if not headers:
            return {}
        hidden = {"authorization", "x-dashscope-workspace", "x-dashscope-workspace-id", "cookie", "set-cookie"}
        result: Dict[str, str] = {}
        for key, value in headers.items():
            if str(key).lower() in hidden:
                result[str(key)] = "***"
            else:
                result[str(key)] = self.redact(value)
        return result

    def has_secret(self, text) -> bool:
        return self.redact(text) != str(text or "")


REDACTOR = Redactor()


def reset_redactor_for_tests() -> None:
    """测试辅助：清空已登记的精确值。"""
    REDACTOR._values = []


def scan_secret_patterns(text: str) -> List[str]:
    """返回命中的模式名列表（不返回值本身）。"""
    if not text:
        return []
    found = []
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            found.append(name)
    return found


class Credentials:
    """环境变量中的凭证集合；repr 永远不暴露值。"""

    def __init__(self, api_key: str, workspace_id: Optional[str], api_key_env: str, workspace_id_env: str):
        self._api_key = SecretValue(api_key)
        self._workspace_id = SecretValue(workspace_id) if workspace_id else None
        self.api_key_env = api_key_env
        self.workspace_id_env = workspace_id_env
        REDACTOR.register(api_key, min_length=8)
        REDACTOR.register(workspace_id, min_length=8)

    @property
    def api_key(self) -> str:
        return self._api_key.reveal()

    @property
    def workspace_id(self) -> Optional[str]:
        return self._workspace_id.reveal() if self._workspace_id else None

    @property
    def has_workspace(self) -> bool:
        return self._workspace_id is not None

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return f"Credentials(api_key=<redacted>, workspace_id=<{'set' if self.has_workspace else 'unset'}>)"


def _read_windows_user_env(name: str) -> Optional[str]:
    """读取用户/系统级环境变量。

    DSH 常驻进程启动后不会自动继承新设置的变量；这里在进程环境缺失时
    回退读取 Windows 注册表中的 Environment，仍然只读取环境变量本身。
    """
    if os.name != "nt":
        return None
    if os.environ.get("BILIKB_DISABLE_USER_ENV_FALLBACK", "").strip() in ("1", "true", "yes"):
        return None
    try:
        import winreg  # type: ignore
    except ImportError:  # pragma: no cover
        return None
    locations = (
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
    )
    for root, path in locations:
        try:
            with winreg.OpenKey(root, path) as key:
                value, _kind = winreg.QueryValueEx(key, name)
        except OSError:
            continue
        if value:
            return os.path.expandvars(str(value))
    return None


def get_env(name: str) -> Optional[str]:
    value = os.environ.get(name)
    if not value:
        value = _read_windows_user_env(name)
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    # 阻止误把占位符当成真实凭证。
    if value.lower() in ("your_api_key", "changeme", "none", "null", "xxx", "<redacted>"):
        return None
    return value


def load_credentials(
    api_key_env: str,
    workspace_id_env: str,
    *,
    require_api_key: bool = True,
    require_workspace: bool = True,
) -> Credentials:
    """读取环境变量；缺失时给出明确提示，绝不打印值。"""
    api_key = get_env(api_key_env)
    workspace_id = get_env(workspace_id_env)
    missing: List[str] = []
    if require_api_key and not api_key:
        missing.append(api_key_env)
    if require_workspace and not workspace_id:
        missing.append(workspace_id_env)
    if missing:
        raise MissingCredentialError(missing)
    return Credentials(api_key or "", workspace_id, api_key_env, workspace_id_env)


def env_status(names: Iterable[str]) -> List[Tuple[str, bool]]:
    return [(name, bool(get_env(name))) for name in names]


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - defensive
            message = str(record.msg)
        record.msg = REDACTOR.redact(message)
        record.args = ()
        if record.exc_info:
            # 异常堆栈也可能带有凭证，交给 formatter 再脱敏一次。
            record.exc_text = REDACTOR.redact(logging.Formatter().formatException(record.exc_info))
        return True


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return REDACTOR.redact(super().format(record))


def setup_logging(log_dir: Path, level: str = "INFO", *, console: bool = True) -> logging.Logger:
    """配置项目日志：文件轮转 + 控制台，所有输出强制脱敏。"""
    logger = logging.getLogger("bilikb")
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    log_dir = Path(log_dir)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        log_dir = Path(".")
    file_handler = RotatingFileHandler(
        str(log_dir / "bilikb.log"), maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    file_handler.addFilter(RedactingFilter())
    logger.addHandler(file_handler)

    if console:
        stream = logging.StreamHandler(stream=sys.stderr)
        stream.setFormatter(RedactingFormatter("%(levelname)s: %(message)s"))
        stream.addFilter(RedactingFilter())
        logger.addHandler(stream)

    # 第三方库降噪，并避免把请求头写进日志。
    for noisy in ("urllib3", "requests", "yt_dlp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return logger


def redact(text) -> str:
    return REDACTOR.redact(text)


def assert_no_secret(text: str) -> None:
    """测试辅助：若文本含未脱敏凭证则抛 AssertionError。"""
    leaked = REDACTOR.has_secret(text)
    patterns = scan_secret_patterns(text)
    if leaked or patterns:
        raise AssertionError(f"text contains potential secret patterns: {patterns or ['registered-value']}")
