from __future__ import annotations

import logging
from pathlib import Path

import pytest
import yaml

from bilikb.config import load_config
from bilikb.errors import ConfigError, MissingCredentialError
from bilikb.security import (
    REDACTOR,
    assert_no_secret,
    env_status,
    load_credentials,
    setup_logging,
    scan_secret_patterns,
)


def test_load_credentials_missing_names_only(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("WORKSPACE_ID", raising=False)
    with pytest.raises(MissingCredentialError) as info:
        load_credentials("DASHSCOPE_API_KEY", "WORKSPACE_ID")
    message = str(info.value)
    assert "DASHSCOPE_API_KEY" in message
    assert "WORKSPACE_ID" in message
    assert "sk-" not in message


def test_load_credentials_does_not_expose_value(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key-value-abcdefghijklmnop")
    monkeypatch.setenv("WORKSPACE_ID", "ws-1234567890")
    creds = load_credentials("DASHSCOPE_API_KEY", "WORKSPACE_ID")
    assert creds.api_key == "test-key-value-abcdefghijklmnop"
    assert "test-key-value" not in repr(creds)
    assert "ws-1234567890" not in repr(creds)


def test_redactor_exact_and_patterns():
    REDACTOR.register("test-secret-value-123456789")
    REDACTOR.register("workspace-abcdef")
    text = (
        "key=" + "test-secret-value-123456789"
        + " ws=" + "workspace-abcdef"
        + " Authorization: " + "Bearer " + "abcdefghijklmnop"
    )
    redacted = REDACTOR.redact(text)
    assert "test-secret-value" not in redacted
    assert "workspace-abcdef" not in redacted
    assert "Bearer ***" in redacted
    assert "***" in redacted


def test_scan_secret_patterns():
    assert scan_secret_patterns("sk-" + "a" * 24)
    assert scan_secret_patterns("LTAI" + "b" * 20)
    assert not scan_secret_patterns("DASHSCOPE_API_KEY")
    assert not scan_secret_patterns("config.yaml 只写环境变量名")


def test_config_rejects_inline_secret(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump({"asr": {"api_key": "sk-" + "a" * 30}}, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ConfigError) as info:
        load_config(config)
    assert "明文凭证" in str(info.value)


def test_config_accepts_env_names(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "app": {"db_path": str(tmp_path / "k.db")},
                "asr": {"api_key_env": "DASHSCOPE_API_KEY", "workspace_id_env": "WORKSPACE_ID"},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    loaded = load_config(config)
    assert loaded.asr.api_key_env == "DASHSCOPE_API_KEY"


def test_logging_redacts_secret(tmp_path):
    REDACTOR.register("test-log-secret-1234567890")
    logger = setup_logging(tmp_path, "INFO", console=False)
    logger.info("calling with test-log-secret-1234567890")
    for handler in logger.handlers:
        handler.flush()
    text = (tmp_path / "bilikb.log").read_text(encoding="utf-8")
    assert "test-log-secret" not in text
    assert "***" in text


def test_env_status_no_values(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-api-key-value")
    status = env_status(["DASHSCOPE_API_KEY", "WORKSPACE_ID"])
    assert status == [("DASHSCOPE_API_KEY", True), ("WORKSPACE_ID", False)]
    assert "test-api-key-value" not in repr(status)


def test_assert_no_secret_helper():
    with pytest.raises(AssertionError):
        assert_no_secret("sk-" + "a" * 24)
    assert_no_secret("普通日志，没有凭证")
