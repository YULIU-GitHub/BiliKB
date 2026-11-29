from __future__ import annotations

import json

from bilikb.cli import main
from bilikb.db import Database
from tests.conftest import make_course


def run(capsys, argv):
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_env_check_missing(tmp_config, capsys, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("WORKSPACE_ID", raising=False)
    code, out, err = run(capsys, ["--config", str(tmp_config.path), "env-check"])
    assert code == 2
    assert "DASHSCOPE_API_KEY" in out
    assert "未设置" in out
    assert "sk-" not in out


def test_env_check_present_does_not_print_value(tmp_config, capsys, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-live-should-not-print-123456")
    monkeypatch.setenv("WORKSPACE_ID", "ws-should-not-print-123456")
    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "env-check"])
    assert code == 0
    assert "test-live-should-not-print" not in out
    assert "ws-should-not-print" not in out


def test_init_db_and_stats(tmp_config, capsys):
    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "init-db"])
    assert code == 0
    assert "数据库已初始化" in out
    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "stats"])
    assert code == 0
    data = json.loads(out)
    assert data["courses"] == 0


def test_list_and_search_and_show(tmp_config, capsys):
    db = Database(tmp_config.app.db_path)
    db.init()
    db.upsert_course(make_course())
    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "list", "--json"])
    assert code == 0
    assert json.loads(out)[0]["id"] == "BV1test00001"

    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "search", "线性代数"])
    assert code == 0
    assert "线性代数" in out

    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "show", "BV1test00001"])
    assert code == 0
    assert "课程简介" in out
    assert "知识大纲" in out


def test_ingest_missing_env_fails_cleanly(tmp_config, capsys, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("WORKSPACE_ID", raising=False)
    code, out, err = run(
        capsys, ["--config", str(tmp_config.path), "ingest", "https://www.bilibili.com/video/BV1test00001"]
    )
    assert code == 2
    assert "缺少环境变量" in err
    assert "sk-" not in err


def test_ask_missing_env_fails_cleanly(tmp_config, capsys, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("WORKSPACE_ID", raising=False)
    code, _, err = run(capsys, ["--config", str(tmp_config.path), "ask", "我学过什么"])
    assert code == 2
    assert "DASHSCOPE_API_KEY" in err


def test_wechat_test_not_configured(tmp_config, capsys, monkeypatch):
    monkeypatch.delenv("DSH_IM_BOT_ID", raising=False)
    monkeypatch.delenv("DSH_IM_TARGET_ID", raising=False)
    code, out, err = run(capsys, ["--config", str(tmp_config.path), "wechat-test"])
    assert code == 2
    assert "未配置主动投递" in err


def test_delete_requires_yes(tmp_config, capsys):
    db = Database(tmp_config.app.db_path)
    db.init()
    db.upsert_course(make_course())
    code, _, err = run(capsys, ["--config", str(tmp_config.path), "delete", "BV1test00001"])
    assert code == 2
    assert "--yes" in err
    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "delete", "BV1test00001", "--yes"])
    assert code == 0
    assert db.get_course("BV1test00001") is None


def test_export(tmp_config, capsys):
    db = Database(tmp_config.app.db_path)
    db.init()
    db.upsert_course(make_course())
    code, out, _ = run(capsys, ["--config", str(tmp_config.path), "export", "BV1test00001"])
    assert code == 0
    assert "已导出" in out
