from __future__ import annotations

import pytest

from bilikb.errors import SummaryError
from bilikb.models import PageInfo, Transcript, TranscriptSegment, VideoMeta
from bilikb.summarize import Summarizer


class FakeLLM:
    def __init__(self, payload):
        self.payload = payload

    def chat_json(self, messages, **kwargs):
        self.messages = messages
        return self.payload


def meta():
    return VideoMeta(
        bvid="BV1test00001",
        aid=1,
        title="线性代数基础",
        uploader="宋浩",
        duration=600,
        source_url="https://www.bilibili.com/video/BV1test00001",
        pages=[PageInfo(page=1, cid=1, part="行列式", duration=600)],
    )


def page():
    return PageInfo(page=1, cid=1, part="行列式", duration=600)


def transcript():
    return Transcript(
        text="大家好，今天讲行列式的性质。" * 20,
        segments=[
            TranscriptSegment(0, 10, "大家好，今天讲行列式的性质。"),
            TranscriptSegment(10, 30, "行列式可以按行展开。"),
        ],
        source="subtitle",
        language="zh-Hans",
    )


def test_summarize_normalizes(tmp_config):
    payload = {
        "summary": "本课程面向零基础学习者，讲解线性代数的基础内容。" * 20,
        "outline": [
            {
                "chapter": "第一章 行列式",
                "start": "0:00",
                "points": [
                    {"title": "行列式的性质", "detail": "按行展开。", "start": 10},
                    {"title": "行列式的计算", "detail": "练习。", "start": "0:01:20"},
                ],
            }
        ],
        "quality_notes": ["字幕完整"],
    }
    summarizer = Summarizer(tmp_config, FakeLLM(payload))
    result = summarizer.summarize(meta(), page(), transcript())
    assert len(result.summary) <= tmp_config.llm.summary_max_chars
    assert result.outline[0].chapter == "第一章 行列式"
    assert result.outline[0].start == "00:00"
    assert result.outline[0].points[0].start == "00:10"
    assert result.outline[0].points[1].start == "00:01:20"
    assert "字幕完整" in result.quality_notes


def test_summarize_accepts_aliases(tmp_config):
    payload = {
        "course_summary": "这是一门课程。" * 30,
        "chapters": [
            {"title": "章节一", "items": [{"name": "知识点", "description": "说明"}]}
        ],
        "notes": ["转写不完整"],
    }
    summarizer = Summarizer(tmp_config, FakeLLM(payload))
    result = summarizer.summarize(meta(), page(), transcript())
    assert result.outline[0].chapter == "章节一"
    assert result.outline[0].points[0].title == "知识点"
    assert "转写不完整" in result.quality_notes


def test_summarize_missing_summary(tmp_config):
    summarizer = Summarizer(tmp_config, FakeLLM({"outline": []}))
    with pytest.raises(SummaryError):
        summarizer.summarize(meta(), page(), transcript())


def test_summarize_empty_transcript(tmp_config):
    summarizer = Summarizer(tmp_config, FakeLLM({}))
    empty = Transcript(text="", source="subtitle")
    with pytest.raises(SummaryError):
        summarizer.summarize(meta(), page(), empty)


def test_outline_depth_one(tmp_config):
    tmp_config.llm.outline_max_depth = 1
    payload = {
        "summary": "简介。" * 50,
        "outline": [
            {"chapter": "章", "points": [{"title": "点1", "detail": "a"}, {"title": "点2", "detail": "b"}]}
        ],
    }
    summarizer = Summarizer(tmp_config, FakeLLM(payload))
    result = summarizer.summarize(meta(), page(), transcript())
    assert [chapter.chapter for chapter in result.outline] == ["点1", "点2"]


def test_prompt_contains_timestamps(tmp_config):
    llm = FakeLLM({"summary": "简介。" * 50, "outline": [{"chapter": "章", "points": []}]})
    summarizer = Summarizer(tmp_config, llm)
    summarizer.summarize(meta(), page(), transcript())
    user_content = llm.messages[1]["content"]
    assert "[00:00]" in user_content
    assert "线性代数基础" in user_content
    assert "只输出一个 JSON" in llm.messages[0]["content"]
