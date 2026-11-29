from __future__ import annotations

from pathlib import Path

import pytest

from bilikb.models import PageInfo, SubtitleProbe, VideoMeta
from bilikb.pipeline import IngestResult as CoreIngestResult
from bilikb.ui_service import UiServices
from tests.conftest import FakeSession, make_course


class FakeBilibili:
    def __init__(self):
        self.session = FakeSession()

    def fetch_meta(self, ref):
        return VideoMeta(
            bvid="BV1test00001",
            aid=1,
            title="线性代数基础",
            uploader="宋浩",
            duration=600,
            source_url=ref.source_url,
            pages=[
                PageInfo(page=1, cid=1, part="行列式", duration=600),
                PageInfo(page=2, cid=2, part="矩阵", duration=300),
            ],
        )

    def probe_subtitle(self, meta, page):
        if page.page == 1:
            return SubtitleProbe("official", "zh-CN")
        return SubtitleProbe("ai", "ai-zh")


class FakePipeline:
    def __init__(self):
        self.calls = []

    def ingest_url(self, url, pages=None, progress=None, stop_event=None):
        self.calls.append({"url": url, "pages": pages})
        if progress:
            progress("subtitle", "检查字幕：P1")
            progress("summary", "生成总结：P1")
        return CoreIngestResult(
            ref=type("Ref", (), {"course_id": lambda self, page: "BV1test00001"})(),
            meta=VideoMeta("BV1test00001", 1, "线性代数基础", "宋浩", 600, url, [PageInfo(1, 1, "", 600)]),
            courses=[make_course()],
        )


def build(tmp_config):
    services = UiServices(tmp_config)
    services.context.bilibili = FakeBilibili()
    return services


def test_env_service_does_not_expose_values(tmp_config, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-api-key-value")
    monkeypatch.setenv("WORKSPACE_ID", "test-workspace-value")
    services = UiServices(tmp_config)
    status = services.env.check()
    assert status["DASHSCOPE_API_KEY"] is True
    assert status["WORKSPACE_ID"] is True
    assert "test-api-key-value" not in repr(status)
    assert "test-workspace-value" not in repr(status)


def test_course_service_list_detail_export_delete(tmp_config):
    services = UiServices(tmp_config)
    services.context.db.upsert_course(make_course())
    items, total = services.courses.list(query="", source="all", sort="created_desc")
    assert total == 1
    assert items[0].id == "BV1test00001"
    assert items[0].source_label == "字幕"

    detail = services.courses.detail("BV1test00001")
    assert detail is not None
    assert detail.summary
    assert detail.outline_text
    assert detail.char_count > 0

    exported = services.courses.export("BV1test00001")
    assert Path(exported).exists()

    assert services.courses.delete("BV1test00001") is True
    assert services.courses.detail("BV1test00001") is None


def test_course_service_search_and_stats(tmp_config):
    services = UiServices(tmp_config)
    services.context.db.upsert_course(make_course())
    hits = services.courses.search("线性代数", top_k=5)
    assert hits
    assert hits[0].course_id == "BV1test00001"
    stats = services.courses.stats()
    assert stats["courses"] == 1
    assert stats["subtitle_courses"] == 1


def test_parse_result(tmp_config):
    services = build(tmp_config)
    parsed = services.ingest.parse("https://www.bilibili.com/video/BV1test00001")
    assert parsed.bv == "BV1test00001"
    assert parsed.title == "线性代数基础"
    assert len(parsed.pages) == 2
    assert parsed.pages[0].subtitle_status == "official"
    assert parsed.pages[0].subtitle_label == "官方字幕"
    assert parsed.pages[1].subtitle_status == "ai"
    assert parsed.is_multi is True


def test_ingest_sync_progress(tmp_config):
    services = build(tmp_config)
    services.context.pipeline = FakePipeline()
    events = []
    result = services.ingest.start(
        "https://www.bilibili.com/video/BV1test00001",
        page_ids=[1],
        mode="sync",
        progress_cb=events.append,
    )
    assert result.ok is True
    assert result.success_count == 1
    assert result.courses[0].id == "BV1test00001"
    assert events
    assert events[0]["stage"] == "subtitle"
    assert events[0]["current_page"] == 1
    assert services.context.pipeline.calls[0]["pages"] == [1]


def test_ingest_queue(tmp_config):
    services = build(tmp_config)
    result = services.ingest.start(
        "https://www.bilibili.com/video/BV1test00001", page_ids=[1, 2], mode="queue"
    )
    assert result.queued is True
    assert len(result.task_ids) == 2
    tasks, total = services.tasks.list()
    assert total == 2
    urls = sorted(task.source_url for task in tasks)
    assert urls[0].endswith("?p=1")
    assert urls[1].endswith("?p=2")


def test_task_cancel_and_retry(tmp_config):
    services = build(tmp_config)
    task = services.context.queue.enqueue("https://www.bilibili.com/video/BV1test00001")
    assert services.tasks.cancel(task.id) is True
    loaded = services.context.db.get_task(task.id)
    assert loaded.status == "canceled"
    retried = services.tasks.retry(task.id)
    assert retried != task.id
    assert services.context.db.get_task(retried) is not None


def test_qa_local_fallback(tmp_config):
    services = UiServices(tmp_config)
    services.context.db.upsert_course(make_course())
    answer = services.qa.ask("我学过什么关于线性代数的内容", user_id="ui-test", use_llm=False)
    assert answer.fallback is True
    assert "仅本地检索" in answer.answer_text
    assert answer.citations
    history = services.qa.history(5)
    assert history[0].user_id == "ui-test"


def test_settings_paths_and_reject_inline_secret(tmp_config):
    services = UiServices(tmp_config)
    paths = services.settings.paths()
    assert "数据库" in paths
    original = services.settings.get_config_text()
    bad = original + '\nasr:\n  api_key: "sk-' + "a" * 30 + '"\n'
    result = services.settings.save_config_text(bad)
    assert result["ok"] is False
    assert services.settings.get_config_text() == original


def test_wechat_unconfigured(tmp_config, monkeypatch):
    monkeypatch.delenv("DSH_IM_BOT_ID", raising=False)
    monkeypatch.delenv("DSH_IM_TARGET_ID", raising=False)
    services = UiServices(tmp_config)
    result = services.wechat.test("hello")
    assert result["sent"] is False
    assert result["code"] == "not-configured"
