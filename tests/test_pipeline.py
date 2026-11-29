from __future__ import annotations

from pathlib import Path

import pytest

from bilikb.errors import BiliKBError, SubtitleError
from bilikb.models import (
    CourseSummary,
    OutlineChapter,
    OutlinePoint,
    PageInfo,
    SubtitleResult,
    Transcript,
    TranscriptSegment,
    VideoMeta,
)
from bilikb.pipeline import IngestResult, IngestService
from bilikb.tasks import Notifier, Worker
from bilikb.wechat import DeliveryResult
from tests.conftest import FakeSession, make_course


class FakeBilibili:
    def __init__(self, transcript=None, fail_pages=None):
        self.session = FakeSession()
        self.transcript = transcript
        self.fail_pages = fail_pages or set()
        self.downloaded = []

    def fetch_meta(self, ref):
        return VideoMeta(
            bvid="BV1test00001",
            aid=1,
            title="线性代数基础",
            uploader="宋浩",
            duration=600,
            source_url=ref.source_url,
            pages=[PageInfo(page=1, cid=1, part="行列式", duration=600)],
        )

    def select_pages(self, meta, ref):
        return meta.pages, ""

    def fetch_subtitles(self, meta, page):
        if page.page in self.fail_pages:
            raise SubtitleError("字幕下载失败")
        if self.transcript is None:
            return SubtitleResult(reason="未找到字幕")
        return SubtitleResult(transcript=self.transcript)

    def download_audio(self, meta, page, dest_dir, progress_cb=None):
        path = Path(dest_dir) / f"{meta.bvid}_p{page.page}.m4a"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake-audio")
        self.downloaded.append(path)
        return type("Audio", (), {"path": path, "size_bytes": 10, "ext": "m4a", "duration_sec": 600})()


class FakeASR:
    def __init__(self):
        self.calls = []

    def transcribe(self, path):
        self.calls.append(path)
        return Transcript(
            text="这是转写文本。",
            segments=[TranscriptSegment(0, 1, "这是转写文本。")],
            source="paraformer",
            language="zh,en",
        )


class FakeSummarizer:
    def __init__(self):
        self.calls = []

    def summarize(self, meta, page, transcript):
        self.calls.append((meta, page, transcript))
        return CourseSummary(
            summary="课程简介" * 60,
            outline=[OutlineChapter("第一章", [OutlinePoint("知识点", "说明", "00:10")], "00:00")],
            quality_notes=[],
        )


def make_service(tmp_config, db, bilibili=None, asr=None):
    return IngestService(
        tmp_config,
        db,
        bilibili
        or FakeBilibili(
            Transcript(
                "线性代数字幕文本" * 100,
                [TranscriptSegment(0, 1, "线性代数字幕文本")],
                "subtitle",
            )
        ),
        FakeSummarizer(),
        asr=asr,
    )


def test_ingest_subtitle_path(tmp_config, db):
    service = make_service(tmp_config, db)
    result = service.ingest_url("https://www.bilibili.com/video/BV1test00001")
    assert result.ok
    assert len(result.courses) == 1
    course = db.get_course("BV1test00001")
    assert course is not None
    assert course.transcript_source == "subtitle"
    assert "第一章" in course.outline_text()
    assert course.summary.startswith("课程简介")


def test_ingest_audio_path(tmp_config, db):
    asr = FakeASR()
    service = make_service(tmp_config, db, bilibili=FakeBilibili(None), asr=asr)
    result = service.ingest_url("https://www.bilibili.com/video/BV1test00001")
    assert result.ok
    assert asr.calls
    course = db.get_course("BV1test00001")
    assert course.transcript_source == "paraformer"
    assert "转写文本" in course.transcript_text
    assert course.transcript_language == "zh,en"


def test_ingest_all_failed_writes_nothing(tmp_config, db):
    service = make_service(tmp_config, db, bilibili=FakeBilibili(None, fail_pages={1}), asr=FakeASR())
    with pytest.raises(BiliKBError):
        service.ingest_url("https://www.bilibili.com/video/BV1test00001")
    assert db.count_courses() == 0


def test_mismatched_subtitle_falls_back_to_asr(tmp_config, db):
    wrong = Transcript(
        text="这是一段完全无关的手机评测内容，和课程标题没有任何关系。" * 40,
        segments=[TranscriptSegment(0, 300, "手机评测")],
        source="subtitle",
        language="ai-zh",
    )
    asr = FakeASR()
    service = make_service(tmp_config, db, bilibili=FakeBilibili(wrong), asr=asr)
    result = service.ingest_url("https://www.bilibili.com/video/BV1test00001")
    assert result.ok
    assert asr.calls
    course = db.get_course("BV1test00001")
    assert course.transcript_source == "paraformer"


class FakeIngest:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def ingest_url(self, url, task_id="", progress=None):
        self.calls.append(url)
        if self.fail:
            raise BiliKBError("模拟失败", code="mock")
        course = make_course()
        return IngestResult(
            ref=type("Ref", (), {"course_id": lambda self, page: "BV1test00001"})(),
            meta=VideoMeta("BV1test00001", 1, "线性代数基础", "宋浩", 600, url, [PageInfo(1, 1, "", 600)]),
            courses=[course],
        )


class FakeDelivery:
    def __init__(self):
        self.messages = []

    def send_long(self, text):
        self.messages.append(text)
        return DeliveryResult(True, "sent", "ok", 1)


def test_worker_success(tmp_config, db):
    task = db.create_task("ingest", "https://www.bilibili.com/video/BV1test00001")
    delivery = FakeDelivery()
    notifier = Notifier(tmp_config, delivery=delivery)
    worker = Worker(tmp_config, db, FakeIngest(), notifier=notifier)
    assert worker.run_once() is True
    loaded = db.get_task(task.id)
    assert loaded.status == "succeeded"
    assert delivery.messages
    assert (Path(tmp_config.app.data_dir) / "notifications" / "outbox.jsonl").exists()


def test_worker_failure(tmp_config, db):
    task = db.create_task("ingest", "https://www.bilibili.com/video/BV1test00001")
    delivery = FakeDelivery()
    notifier = Notifier(tmp_config, delivery=delivery)
    worker = Worker(tmp_config, db, FakeIngest(fail=True), notifier=notifier)
    assert worker.run_once() is True
    loaded = db.get_task(task.id)
    assert loaded.status == "failed"
    assert loaded.error_code == "mock"
    assert delivery.messages
