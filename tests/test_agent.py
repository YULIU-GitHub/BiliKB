from __future__ import annotations

from bilikb.agent import AgentService, is_list_query, is_status_query
from bilikb.models import (
    AgentReply,
    CourseSummary,
    OutlineChapter,
    OutlinePoint,
    PageInfo,
    VideoMeta,
)
from bilikb.pipeline import IngestResult
from bilikb.qa import QAAnswer
from bilikb.tasks import TaskQueue
from tests.conftest import make_course


class FakeIngest:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def ingest_url(self, url, **kwargs):
        self.calls.append(url)
        if self.fail:
            from bilikb.errors import BiliKBError

            raise BiliKBError("模拟失败")
        course = make_course()
        return IngestResult(
            ref=type("Ref", (), {"course_id": lambda self, page: "BV1test00001"})(),
            meta=VideoMeta("BV1test00001", 1, "线性代数基础", "宋浩", 600, url, [PageInfo(1, 1, "", 600)]),
            courses=[course],
        )


class FakeQA:
    def __init__(self):
        self.calls = []

    def answer(self, question, user_id=""):
        self.calls.append((question, user_id))
        return QAAnswer(text="这是回答。", hits=[], cited_ids=["BV1test00001"], used_llm=True)


def build(tmp_config, db, fail=False, queue=True):
    return AgentService(
        tmp_config,
        db,
        FakeIngest(fail=fail),
        FakeQA(),
        task_queue=TaskQueue(db, tmp_config) if queue else None,
    )


def test_status_and_list_intents():
    assert is_status_query("任务状态怎么样了")
    assert is_status_query("转写好了吗")
    assert not is_status_query("状态机是什么")
    assert is_list_query("我学过什么")
    assert is_list_query("课程列表")
    assert not is_list_query("我学过什么关于线性代数的内容")


def test_handle_url_sync(tmp_config, db):
    agent = build(tmp_config, db)
    reply = agent.handle("https://www.bilibili.com/video/BV1test00001")
    assert reply.kind == "ingest"
    assert reply.course_ids == ["BV1test00001"]
    assert "线性代数" in reply.text


def test_handle_url_queue(tmp_config, db):
    agent = build(tmp_config, db)
    reply = agent.handle("https://www.bilibili.com/video/BV1test00001", prefer_queue=True)
    assert reply.kind == "ingest"
    assert reply.task_id
    task = db.get_task(reply.task_id)
    assert task.status == "queued"


def test_handle_status(tmp_config, db):
    task = db.create_task("ingest", "https://www.bilibili.com/video/BV1test00001")
    agent = build(tmp_config, db)
    reply = agent.handle("任务状态")
    assert reply.kind == "status"
    assert task.id[:8] in reply.text


def test_handle_list(tmp_config, db):
    db.upsert_course(make_course())
    agent = build(tmp_config, db)
    reply = agent.handle("我学过什么")
    assert reply.kind == "list"
    assert "线性代数" in reply.text


def test_handle_qa(tmp_config, db):
    agent = build(tmp_config, db)
    reply = agent.handle("线性代数是什么")
    assert reply.kind == "qa"
    assert reply.text == "这是回答。"


def test_handle_url_error(tmp_config, db):
    agent = build(tmp_config, db, fail=True)
    reply = agent.handle("https://www.bilibili.com/video/BV1test00001")
    assert reply.kind == "error"
    assert "模拟失败" in reply.text


def test_handle_empty(tmp_config, db):
    agent = build(tmp_config, db)
    assert agent.handle("").kind == "error"
