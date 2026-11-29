"""统一异常类型。

所有面向用户的错误信息都必须经过脱敏，不得包含 API Key / Workspace ID。
"""

from __future__ import annotations

from typing import Any, Dict, Optional


class BiliKBError(Exception):
    """项目基础异常。"""

    code = "bilikb-error"

    def __init__(self, message: str, *, code: Optional[str] = None, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.user_message = message
        if code:
            self.code = code
        self.details = details or {}

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.user_message


class ConfigError(BiliKBError):
    code = "config-error"


class MissingCredentialError(BiliKBError):
    code = "missing-credential"

    def __init__(self, names):
        names = list(names)
        self.names = names
        joined = "、".join(names)
        super().__init__(
            f"缺少环境变量 {joined}。请先在系统环境变量中设置后重新打开终端；"
            "本程序不会读取、打印或记录任何密钥明文。",
            code="missing-credential",
            details={"missing": names},
        )


class UnsupportedUrlError(BiliKBError):
    code = "unsupported-url"


class BilibiliError(BiliKBError):
    code = "bilibili-error"

    def __init__(self, message: str, *, bili_code: Optional[int] = None, details=None):
        super().__init__(message, code="bilibili-error", details=details)
        self.bili_code = bili_code


class SubtitleError(BiliKBError):
    code = "subtitle-error"


class AudioDownloadError(BiliKBError):
    code = "audio-download-error"


class AsrError(BiliKBError):
    code = "asr-error"


class UploadError(AsrError):
    code = "asr-upload-error"


class AsrTaskFailed(AsrError):
    code = "asr-task-failed"

    def __init__(self, task_id: str, message: str, *, error_code: str = ""):
        self.task_id = task_id
        self.error_code = error_code
        suffix = f"，错误码：{error_code}" if error_code else ""
        super().__init__(f"Paraformer 转写失败（task_id={task_id}{suffix}）：{message}", code="asr-task-failed")


class LLMError(BiliKBError):
    code = "llm-error"

    def __init__(self, message: str, *, status: Optional[int] = None, error_code: str = ""):
        super().__init__(message, code="llm-error")
        self.status = status
        self.error_code = error_code


class SummaryError(BiliKBError):
    code = "summary-error"


class DeliveryError(BiliKBError):
    code = "delivery-error"


class DatabaseError(BiliKBError):
    code = "database-error"
