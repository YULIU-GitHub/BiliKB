from __future__ import annotations

import json

from bilikb.db import Database
from tests.conftest import make_course


def test_upsert_and_get(db):
    course = make_course()
    db.upsert_course(course)
    loaded = db.get_course(course.id)
    assert loaded is not None
    assert loaded.title == course.title
    assert loaded.summary == course.summary
    assert db.count_courses() == 1

    course.summary = "更新后的简介"
    db.upsert_course(course)
    loaded = db.get_course(course.id)
    assert loaded.summary == "更新后的简介"
    assert db.count_courses() == 1


def test_chinese_fts_search(db):
    db.upsert_course(make_course("BV1aaa", "线性代数基础"))
    db.upsert_course(
        make_course(
            "BV1bbb",
            "Python 装饰器",
            transcript="Python 装饰器可以在不修改原函数的情况下增加功能。",
            summary="讲解 Python 装饰器与闭包。",
        )
    )
    hits = db.search_courses("我学过什么关于线性代数的内容", top_k=5)
    assert hits
    assert hits[0].course.id == "BV1aaa"
    assert "线性" in hits[0].matched_terms

    hits = db.search_courses("python 装饰器", top_k=5)
    assert hits
    assert hits[0].course.id == "BV1bbb"


def test_fts_top_k(db):
    for index in range(5):
        db.upsert_course(make_course(f"BV1{index:03d}", f"线性代数 第{index}讲"))
    hits = db.search_courses("线性代数", top_k=2)
    assert len(hits) == 2


def test_search_no_result(db):
    db.upsert_course(make_course())
    assert db.search_courses("量子力学", top_k=5) == []


def test_delete_course(db):
    course = make_course()
    db.upsert_course(course)
    assert db.delete_course(course.id) is True
    assert db.get_course(course.id) is None
    assert db.search_courses("线性代数", 5) == []


def test_qa_log(db):
    db.upsert_course(make_course())
    qa_id = db.log_qa("user-1", "我学过什么", "你学过线性代数", ["BV1test00001"])
    assert qa_id
    recent = db.recent_qa(5)
    assert recent[0]["question"] == "我学过什么"
    assert json.loads(recent[0]["cited_course_ids"]) == ["BV1test00001"]


def test_tasks_lifecycle(db):
    task = db.create_task("ingest", "https://www.bilibili.com/video/BV1test00001")
    assert task.status == "queued"
    claimed = db.claim_next_task()
    assert claimed is not None
    assert claimed.id == task.id
    assert claimed.status == "running"
    assert db.claim_next_task() is None
    db.update_task(task.id, status="succeeded", stage="done", message="ok")
    loaded = db.get_task(task.id)
    assert loaded.status == "succeeded"
    assert db.task_counts()["succeeded"] == 1
    assert len(db.list_tasks()) == 1


def test_stats(db):
    db.upsert_course(make_course())
    stats = db.stats()
    assert stats["courses"] == 1
    assert stats["transcript_chars"] > 0
    assert stats["db_path"].endswith("knowledge.db")
