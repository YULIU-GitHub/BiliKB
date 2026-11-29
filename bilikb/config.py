"""配置加载与校验。

``config.yaml`` 只允许写环境变量名（如 ``api_key_env: DASHSCOPE_API_KEY``），
不允许写任何凭证值。加载时会做一次静态泄漏检查。
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from .errors import ConfigError
from .security import scan_secret_patterns

DEFAULT_CONFIG: Dict[str, Any] = {
    "app": {
        "data_dir": "./data",
        "db_path": "./data/knowledge.db",
        "log_dir": "./data/logs",
        "log_level": "INFO",
        "ingest_mode": "sync",
    },
    "bilibili": {
        "prefer_subtitle_lang": ["zh-Hans", "zh-CN", "ai-zh"],
        "audio_download_dir": "./data/audio",
        "cookies_file": "",
        "max_pages": 50,
        "min_subtitle_chars_per_sec": 1.2,
        "max_subtitle_chars_per_sec": 8.0,
    },
    "asr": {
        "provider": "aliyun_paraformer",
        "model": "paraformer-v2",
        "api_key_env": "DASHSCOPE_API_KEY",
        "workspace_id_env": "WORKSPACE_ID",
        "region": "cn-beijing",
        "audio_download_dir": "./data/audio",
        "language_hints": ["zh", "en"],
        "upload_timeout_sec": 300,
        "poll_interval_sec": 5,
        "max_poll_sec": 3600,
        "upload_retries": 2,
        "base_url": "https://dashscope.aliyuncs.com",
    },
    "llm": {
        "provider": "dashscope",
        "model": "qwen-plus",
        "api_key_env": "DASHSCOPE_API_KEY",
        "workspace_id_env": "WORKSPACE_ID",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "summary_max_chars": 400,
        "outline_max_depth": 2,
        "qa_top_k": 5,
        "timeout_sec": 120,
        "max_input_chars": 60000,
        "temperature": 0.3,
        "max_retries": 3,
    },
    "wechat": {
        "enabled": True,
        "segment_max_chars": 1800,
        "notify_on_task_complete": True,
        "delivery_base_url": "",
        "bot_id_env": "DSH_IM_BOT_ID",
        "target_id_env": "DSH_IM_TARGET_ID",
    },
    "ui": {
        "page_size": 50,
        "task_auto_refresh_sec": 5,
        "theme": "light",
        "remember_last_page": True,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _as_str(value: Any, name: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigError(f"配置项 {name} 必须是字符串")
    return value


def _as_int(value: Any, name: str, minimum: Optional[int] = None) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"配置项 {name} 必须是整数")
    if minimum is not None and number < minimum:
        raise ConfigError(f"配置项 {name} 不能小于 {minimum}")
    return number


def _as_float(value: Any, name: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ConfigError(f"配置项 {name} 必须是数字")


def _as_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "yes", "1", "on"):
            return True
        if lowered in ("false", "no", "0", "off"):
            return False
    raise ConfigError(f"配置项 {name} 必须是布尔值")


def _as_list(value: Any, name: str) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ConfigError(f"配置项 {name} 必须是列表")
    return [str(item) for item in value]


def _validate_no_inline_secrets(raw: Dict[str, Any], source: str) -> None:
    """禁止在配置文件里写凭证值。"""
    suspicious_keys = ("api_key", "apikey", "access_key_id", "access_key_secret", "token", "password", "secret")
    found: List[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                key_text = str(key)
                child = f"{path}.{key_text}" if path else key_text
                lowered = key_text.lower()
                if any(lowered == item or lowered.endswith("_" + item) for item in suspicious_keys):
                    if isinstance(value, str) and value.strip() and not lowered.endswith("_env"):
                        found.append(child)
                walk(value, child)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{path}[{index}]")
        elif isinstance(node, str):
            patterns = scan_secret_patterns(node)
            if patterns:
                found.append(f"{path}（疑似 {', '.join(patterns)}）")

    walk(raw, "")
    if found:
        raise ConfigError(
            "配置文件疑似包含明文凭证，已拒绝加载："
            + "、".join(found)
            + "。请删除具体值，只保留环境变量名。"
        )


@dataclass
class AppConfig:
    data_dir: Path
    db_path: Path
    log_dir: Path
    log_level: str = "INFO"
    ingest_mode: str = "sync"


@dataclass
class BilibiliConfig:
    prefer_subtitle_lang: List[str] = field(default_factory=lambda: ["zh-Hans", "zh-CN", "ai-zh"])
    audio_download_dir: Path = field(default_factory=lambda: Path("./data/audio"))
    cookies_file: str = ""
    max_pages: int = 50
    min_subtitle_chars_per_sec: float = 1.2
    max_subtitle_chars_per_sec: float = 8.0


@dataclass
class AsrConfig:
    provider: str = "aliyun_paraformer"
    model: str = "paraformer-v2"
    api_key_env: str = "DASHSCOPE_API_KEY"
    workspace_id_env: str = "WORKSPACE_ID"
    region: str = "cn-beijing"
    audio_download_dir: Path = field(default_factory=lambda: Path("./data/audio"))
    language_hints: List[str] = field(default_factory=lambda: ["zh", "en"])
    upload_timeout_sec: int = 300
    poll_interval_sec: int = 5
    max_poll_sec: int = 3600
    upload_retries: int = 2
    base_url: str = "https://dashscope.aliyuncs.com"


@dataclass
class LLMConfig:
    provider: str = "dashscope"
    model: str = "qwen-plus"
    api_key_env: str = "DASHSCOPE_API_KEY"
    workspace_id_env: str = "WORKSPACE_ID"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    summary_max_chars: int = 400
    outline_max_depth: int = 2
    qa_top_k: int = 5
    timeout_sec: int = 120
    max_input_chars: int = 60000
    temperature: float = 0.3
    max_retries: int = 3


@dataclass
class WeChatConfig:
    enabled: bool = True
    segment_max_chars: int = 1800
    notify_on_task_complete: bool = True
    delivery_base_url: str = ""
    bot_id_env: str = "DSH_IM_BOT_ID"
    target_id_env: str = "DSH_IM_TARGET_ID"


@dataclass
class Config:
    path: Path
    root: Path
    app: AppConfig
    bilibili: BilibiliConfig
    asr: AsrConfig
    llm: LLMConfig
    wechat: WeChatConfig
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    def ensure_dirs(self) -> None:
        self.app.data_dir.mkdir(parents=True, exist_ok=True)
        self.app.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.app.log_dir.mkdir(parents=True, exist_ok=True)
        (Path(self.app.data_dir) / "exports").mkdir(parents=True, exist_ok=True)
        self.bilibili.audio_download_dir.mkdir(parents=True, exist_ok=True)


def default_config_path() -> Path:
    env_path = os.environ.get("BILIKB_CONFIG")
    if env_path:
        return Path(env_path).expanduser()
    cwd_config = Path.cwd() / "config.yaml"
    if cwd_config.exists():
        return cwd_config
    return Path(__file__).resolve().parent.parent / "config.yaml"


def load_config(path: Optional[Path] = None) -> Config:
    config_path = Path(path).expanduser() if path else default_config_path()
    if not config_path.is_absolute():
        config_path = (Path.cwd() / config_path).resolve()
    if not config_path.exists():
        raise ConfigError(f"找不到配置文件：{config_path}。请复制 config.example.yaml 为 config.yaml。")

    try:
        raw_text = config_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"读取配置文件失败：{exc}")

    try:
        loaded = yaml.safe_load(raw_text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"配置文件不是合法 YAML：{exc}")
    if not isinstance(loaded, dict):
        raise ConfigError("配置文件顶层必须是映射（key: value）")

    _validate_no_inline_secrets(loaded, str(config_path))
    merged = _deep_merge(DEFAULT_CONFIG, loaded)
    root = config_path.parent.resolve()

    app_raw = merged.get("app") or {}
    bili_raw = merged.get("bilibili") or {}
    asr_raw = merged.get("asr") or {}
    llm_raw = merged.get("llm") or {}
    wechat_raw = merged.get("wechat") or {}

    def resolve(value: str, base: Path) -> Path:
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            candidate = (base / candidate).resolve()
        return candidate

    data_dir = resolve(_as_str(app_raw.get("data_dir"), "app.data_dir"), root)
    db_path = resolve(_as_str(app_raw.get("db_path"), "app.db_path"), root)
    log_dir = resolve(_as_str(app_raw.get("log_dir"), "app.log_dir"), root)
    audio_dir = resolve(_as_str(bili_raw.get("audio_download_dir"), "bilibili.audio_download_dir"), root)
    asr_audio_dir = resolve(_as_str(asr_raw.get("audio_download_dir"), "asr.audio_download_dir"), root)

    ingest_mode = _as_str(app_raw.get("ingest_mode"), "app.ingest_mode") or "sync"
    if ingest_mode not in ("sync", "queue"):
        raise ConfigError("app.ingest_mode 只能是 sync 或 queue")

    app = AppConfig(
        data_dir=data_dir,
        db_path=db_path,
        log_dir=log_dir,
        log_level=_as_str(app_raw.get("log_level"), "app.log_level").upper() or "INFO",
        ingest_mode=ingest_mode,
    )
    bilibili = BilibiliConfig(
        prefer_subtitle_lang=_as_list(bili_raw.get("prefer_subtitle_lang"), "bilibili.prefer_subtitle_lang")
        or ["zh-Hans", "zh-CN", "ai-zh"],
        audio_download_dir=audio_dir,
        cookies_file=_as_str(bili_raw.get("cookies_file"), "bilibili.cookies_file"),
        max_pages=_as_int(bili_raw.get("max_pages"), "bilibili.max_pages", 1),
        min_subtitle_chars_per_sec=_as_float(
            bili_raw.get("min_subtitle_chars_per_sec", 1.2), "bilibili.min_subtitle_chars_per_sec"
        ),
        max_subtitle_chars_per_sec=_as_float(
            bili_raw.get("max_subtitle_chars_per_sec", 8.0), "bilibili.max_subtitle_chars_per_sec"
        ),
    )
    asr = AsrConfig(
        provider=_as_str(asr_raw.get("provider"), "asr.provider") or "aliyun_paraformer",
        model=_as_str(asr_raw.get("model"), "asr.model") or "paraformer-v2",
        api_key_env=_as_str(asr_raw.get("api_key_env"), "asr.api_key_env") or "DASHSCOPE_API_KEY",
        workspace_id_env=_as_str(asr_raw.get("workspace_id_env"), "asr.workspace_id_env") or "WORKSPACE_ID",
        region=_as_str(asr_raw.get("region"), "asr.region") or "cn-beijing",
        audio_download_dir=asr_audio_dir,
        language_hints=_as_list(asr_raw.get("language_hints"), "asr.language_hints") or ["zh", "en"],
        upload_timeout_sec=_as_int(asr_raw.get("upload_timeout_sec"), "asr.upload_timeout_sec", 1),
        poll_interval_sec=_as_int(asr_raw.get("poll_interval_sec"), "asr.poll_interval_sec", 1),
        max_poll_sec=_as_int(asr_raw.get("max_poll_sec"), "asr.max_poll_sec", 1),
        upload_retries=_as_int(asr_raw.get("upload_retries"), "asr.upload_retries", 0),
        base_url=(_as_str(asr_raw.get("base_url"), "asr.base_url") or "https://dashscope.aliyuncs.com").rstrip("/"),
    )
    llm = LLMConfig(
        provider=_as_str(llm_raw.get("provider"), "llm.provider") or "dashscope",
        model=_as_str(llm_raw.get("model"), "llm.model") or "qwen-plus",
        api_key_env=_as_str(llm_raw.get("api_key_env"), "llm.api_key_env") or "DASHSCOPE_API_KEY",
        workspace_id_env=_as_str(llm_raw.get("workspace_id_env"), "llm.workspace_id_env") or "WORKSPACE_ID",
        base_url=(_as_str(llm_raw.get("base_url"), "llm.base_url") or "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/"),
        summary_max_chars=_as_int(llm_raw.get("summary_max_chars"), "llm.summary_max_chars", 100),
        outline_max_depth=_as_int(llm_raw.get("outline_max_depth"), "llm.outline_max_depth", 1),
        qa_top_k=_as_int(llm_raw.get("qa_top_k"), "llm.qa_top_k", 1),
        timeout_sec=_as_int(llm_raw.get("timeout_sec"), "llm.timeout_sec", 1),
        max_input_chars=_as_int(llm_raw.get("max_input_chars"), "llm.max_input_chars", 500),
        temperature=_as_float(llm_raw.get("temperature"), "llm.temperature"),
        max_retries=_as_int(llm_raw.get("max_retries"), "llm.max_retries", 1),
    )
    if not (0 <= llm.temperature <= 2):
        raise ConfigError("llm.temperature 必须在 0 到 2 之间")
    wechat = WeChatConfig(
        enabled=_as_bool(wechat_raw.get("enabled"), "wechat.enabled"),
        segment_max_chars=_as_int(wechat_raw.get("segment_max_chars"), "wechat.segment_max_chars", 200),
        notify_on_task_complete=_as_bool(
            wechat_raw.get("notify_on_task_complete"), "wechat.notify_on_task_complete"
        ),
        delivery_base_url=_as_str(wechat_raw.get("delivery_base_url"), "wechat.delivery_base_url").rstrip("/"),
        bot_id_env=_as_str(wechat_raw.get("bot_id_env"), "wechat.bot_id_env") or "DSH_IM_BOT_ID",
        target_id_env=_as_str(wechat_raw.get("target_id_env"), "wechat.target_id_env") or "DSH_IM_TARGET_ID",
    )

    config = Config(
        path=config_path,
        root=root,
        app=app,
        bilibili=bilibili,
        asr=asr,
        llm=llm,
        wechat=wechat,
        raw=merged,
    )
    if bilibili.cookies_file:
        cookie_path = Path(bilibili.cookies_file).expanduser()
        if not cookie_path.is_absolute():
            cookie_path = (root / cookie_path).resolve()
        config.bilibili.cookies_file = str(cookie_path)
    return config


def credential_env_names(config: Config) -> Tuple[str, str]:
    return config.asr.api_key_env, config.asr.workspace_id_env
