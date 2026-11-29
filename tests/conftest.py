"""pytest 公共夹具。"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bilikb.config import DEFAULT_CONFIG, load_config  # noqa: E402
from bilikb.db import Database  # noqa: E402
from bilikb.models import Course  # noqa: E402
from bilikb.security import Credentials, reset_redactor_for_tests  # noqa: E402


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=None, headers=None):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.content = content if content is not None else text.encode("utf-8")
        self.headers = headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeSession:
    """按 URL 子串匹配的假 requests.Session。"""

    def __init__(self, get_responses=None, post_responses=None):
        self.get_responses = {key: list(value) for key, value in (get_responses or {}).items()}
        self.post_responses = {key: list(value) for key, value in (post_responses or {}).items()}
        self.calls = []
        self.headers = {}

    def _pick(self, mapping, url):
        for key, responses in mapping.items():
            if key in url:
                if len(responses) > 1:
                    return responses.pop(0)
                return responses[0]
        raise AssertionError(f"unexpected HTTP call: {url}")

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self._pick(self.get_responses, url)

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self._pick(self.post_responses, url)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    reset_redactor_for_tests()
    monkeypatch.setenv("BILIKB_DISABLE_USER_ENV_FALLBACK", "1")
    for name in ("DASHSCOPE_API_KEY", "WORKSPACE_ID", "DSH_IM_BOT_ID", "DSH_IM_TARGET_ID", "DSH_WEB_URL", "BILIKB_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    yield
    reset_redactor_for_tests()


@pytest.fixture
def credentials():
    return Credentials("test-api-key-not-real-123456", "ws-test-123456", "DASHSCOPE_API_KEY", "WORKSPACE_ID")


@pytest.fixture
def tmp_config(tmp_path):
    raw = copy.deepcopy(DEFAULT_CONFIG)
    raw["app"]["data_dir"] = str(tmp_path / "data")
    raw["app"]["db_path"] = str(tmp_path / "data" / "knowledge.db")
    raw["app"]["log_dir"] = str(tmp_path / "data" / "logs")
    raw["bilibili"]["audio_download_dir"] = str(tmp_path / "data" / "audio")
    raw["asr"]["audio_download_dir"] = str(tmp_path / "data" / "audio")
    raw["asr"]["poll_interval_sec"] = 1
    raw["asr"]["max_poll_sec"] = 5
    raw["llm"]["qa_top_k"] = 5
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    config = load_config(config_path)
    config.ensure_dirs()
    return config


@pytest.fixture
def db(tmp_config):
    database = Database(tmp_config.app.db_path)
    database.init()
    return database


def make_course(course_id="BV1test00001", title="线性代数基础", transcript=None, summary=None):
    transcript = transcript or (
        "今天学习行列式的性质。行列式可以按行展开，矩阵的初等变换不改变秩。"
        "线性代数在机器学习中非常重要。"
    )
    summary = summary or "本课程讲解线性代数基础，包括行列式、矩阵与线性方程组，适合零基础学习者。"
    return Course(
        id=course_id,
        bvid=course_id.split("_p")[0],
        page=1,
        title=title,
        uploader="宋浩",
        duration_sec=600,
        source_url=f"https://www.bilibili.com/video/{course_id.split('_p')[0]}",
        transcript_source="subtitle",
        transcript_language="zh-Hans",
        transcript_text=transcript,
        transcript_segments_json="[]",
        summary=summary,
        outline_json='[{"chapter":"第一章 行列式","start":"00:00","points":[{"title":"行列式的性质","detail":"按行展开","start":"00:10"}]}]',
        quality_notes="[]",
        created_at="",
        updated_at="",
    )
