from __future__ import annotations

import pytest

from bilikb.errors import LLMError
from bilikb.qa import QAService
from tests.conftest import make_course


class FakeLLM:
    def __init__(self, answer="你学过线性代数，重点是行列式。", error=None):
        self.answer = answer
        self.error = error

    def chat(self, messages, **kwargs):
        self.messages = messages
        if self.error:
            raise self.error
        return self.answer


def test_qa_with_hits(db, tmp_config):
    db.upsert_course(make_course())
    llm = FakeLLM()
    qa = QAService(tmp_config, db, llm)
    answer = qa.answer("我学过什么关于线性代数的内容", user_id="u1")
    assert "线性代数" in answer.text
    assert "参考课程" in answer.text
    assert "BV1test00001" in answer.text
    assert answer.used_llm is True
    assert answer.cited_ids == ["BV1test00001"]
    assert "课程资料" in llm.messages[1]["content"]
    recent = db.recent_qa(1)
    assert recent[0]["user_id"] == "u1"


def test_qa_no_hits(db, tmp_config):
    qa = QAService(tmp_config, db, FakeLLM())
    answer = qa.answer("量子力学", user_id="u1")
    assert "没有找到" in answer.text
    assert answer.hits == []
    assert answer.cited_ids == []


def test_qa_fallback_on_llm_error(db, tmp_config):
    db.upsert_course(make_course())
    qa = QAService(tmp_config, db, FakeLLM(error=LLMError("boom")))
    answer = qa.answer("线性代数", user_id="u1")
    assert answer.used_llm is False
    assert "本地检索结果" in answer.text
    assert "参考课程" in answer.text
    assert "test-api-key" not in answer.text


def test_qa_context_limit(db, tmp_config):
    for index in range(5):
        db.upsert_course(make_course(f"BV1{index:03d}", f"线性代数 第{index}讲"))
    qa = QAService(tmp_config, db, FakeLLM())
    answer = qa.answer("线性代数", top_k=2)
    assert len(answer.hits) == 2
