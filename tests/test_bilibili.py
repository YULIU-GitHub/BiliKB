from __future__ import annotations

import pytest

import bilikb.bilibili as bilibili_module
from bilikb.bilibili import (
    BilibiliClient,
    BilibiliRef,
    extract_bilibili_url,
    parse_bilibili_url,
)
from bilikb.errors import UnsupportedUrlError
from bilikb.models import PageInfo, VideoMeta
from tests.conftest import FakeResponse, FakeSession


def test_parse_bv_url():
    ref = parse_bilibili_url("https://www.bilibili.com/video/BV1GJ411x7h7?p=3&spm=abc")
    assert ref.bvid == "BV1GJ411x7h7"
    assert ref.page == 3
    assert ref.course_id(3) == "BV1GJ411x7h7_p3"
    assert ref.course_id(1) == "BV1GJ411x7h7"


def test_parse_av_url():
    ref = parse_bilibili_url("https://www.bilibili.com/video/av52080698")
    assert ref.aid == 52080698
    assert ref.key == "av52080698"


def test_parse_bare_ids():
    assert parse_bilibili_url("BV1GJ411x7h7").bvid == "BV1GJ411x7h7"
    assert parse_bilibili_url("av52080698").aid == 52080698


def test_parse_short_link(monkeypatch):
    def fake_resolve(url, session=None):
        return "https://www.bilibili.com/video/BV1GJ411x7h7?p=2"

    monkeypatch.setattr(bilibili_module, "resolve_short_url", fake_resolve)
    ref = parse_bilibili_url("https://b23.tv/abcd")
    assert ref.bvid == "BV1GJ411x7h7"
    assert ref.page == 2


def test_reject_non_bilibili():
    with pytest.raises(UnsupportedUrlError):
        parse_bilibili_url("https://example.com/video/BV1GJ411x7h7")


def test_extract_url_from_text():
    text = "帮我看看这个 https://www.bilibili.com/video/BV1GJ411x7h7?p=1 讲了什么"
    assert extract_bilibili_url(text) == "https://www.bilibili.com/video/BV1GJ411x7h7?p=1"
    assert extract_bilibili_url("BV1GJ411x7h7") == "BV1GJ411x7h7"
    assert extract_bilibili_url("我学过什么") is None


def test_fetch_meta():
    data = {
        "code": 0,
        "data": {
            "bvid": "BV1test00001",
            "aid": 123,
            "title": "线性代数",
            "duration": 600,
            "owner": {"name": "宋浩"},
            "pages": [
                {"page": 1, "cid": 111, "part": "行列式", "duration": 300},
                {"page": 2, "cid": 222, "part": "矩阵", "duration": 300},
            ],
        },
    }
    session = FakeSession(get_responses={"api.bilibili.com": [FakeResponse(200, data)]})
    client = BilibiliClient(__import__("types").SimpleNamespace(bilibili=__import__("types").SimpleNamespace(cookies_file="", max_pages=50)), session=session)
    meta = client.fetch_meta(BilibiliRef(bvid="BV1test00001", aid=None, page=1, source_url="https://www.bilibili.com/video/BV1test00001"))
    assert meta.title == "线性代数"
    assert meta.uploader == "宋浩"
    assert len(meta.pages) == 2
    assert meta.page(2).cid == 222


def test_choose_language(tmp_config):
    client = BilibiliClient(tmp_config)
    assert client._choose_language(["en-US", "zh-Hans", "ai-zh"]) == "zh-Hans"
    assert client._choose_language(["en-US", "ai-zh"]) == "ai-zh"
    assert client._choose_language(["en-US"]) == "en-US"


def test_choose_track():
    formats = [
        {"ext": "m4a", "url": "u1"},
        {"ext": "vtt", "url": "u2"},
    ]
    assert BilibiliClient._choose_track(formats)["ext"] == "vtt"


def test_select_pages_limit(tmp_config):
    client = BilibiliClient(tmp_config)
    meta = VideoMeta(
        bvid="BV1test00001",
        aid=1,
        title="多 P 课程",
        uploader="u",
        duration=300,
        source_url="url",
        pages=[PageInfo(page=i, cid=i, part=f"P{i}", duration=100) for i in range(1, 6)],
    )
    tmp_config.bilibili.max_pages = 2
    pages, note = client.select_pages(meta, BilibiliRef(bvid="BV1test00001", aid=None, page=1, source_url="url"))
    assert len(pages) == 2
    assert "只处理前 2 个" in note


def test_select_specific_page(tmp_config):
    client = BilibiliClient(tmp_config)
    meta = VideoMeta(
        bvid="BV1test00001",
        aid=1,
        title="多 P 课程",
        uploader="u",
        duration=300,
        source_url="url",
        pages=[PageInfo(page=1, cid=1, part="一"), PageInfo(page=2, cid=2, part="二")],
    )
    pages, note = client.select_pages(meta, BilibiliRef(bvid="BV1test00001", aid=None, page=2, source_url="url"))
    assert [p.page for p in pages] == [2]
    assert note == ""


def test_explicit_page_one_only(tmp_config):
    ref = parse_bilibili_url("https://www.bilibili.com/video/BV1GJ411x7h7?p=1")
    assert ref.explicit_page is True
    assert ref.page == 1
    client = BilibiliClient(tmp_config)
    meta = VideoMeta(
        bvid="BV1GJ411x7h7",
        aid=1,
        title="多 P 课程",
        uploader="u",
        duration=300,
        source_url="url",
        pages=[PageInfo(page=1, cid=1, part="一"), PageInfo(page=2, cid=2, part="二")],
    )
    pages, note = client.select_pages(meta, ref)
    assert [p.page for p in pages] == [1]
    assert note == ""


def test_fetch_subtitles_prefers_full_coverage(tmp_config):
    import json

    from tests.conftest import FakeResponse, FakeSession

    wrong = {
        "body": [
            {"from": 0, "to": 20, "content": "错误字幕"},
            {"from": 20, "to": 40, "content": "仍然错误"},
        ]
    }
    correct = {
        "body": [
            {"from": 0, "to": 50, "content": "正确的字幕内容"},
            {"from": 50, "to": 95, "content": "覆盖到视频结尾"},
        ]
    }
    session = FakeSession(
        get_responses={
            "player/wbi/v2": [
                FakeResponse(
                    200,
                    {
                        "code": 0,
                        "data": {
                            "subtitle": {
                                "subtitles": [
                                    {"lan": "zh-Hans", "type": 0, "subtitle_url": "https://sub-bad.example/x"},
                                    {"lan": "zh-CN", "type": 0, "subtitle_url": "https://sub-good.example/x"},
                                ]
                            }
                        },
                    },
                )
            ],
            "sub-bad.example": [FakeResponse(200, text=json.dumps(wrong, ensure_ascii=False))],
            "sub-good.example": [FakeResponse(200, text=json.dumps(correct, ensure_ascii=False))],
        }
    )
    client = BilibiliClient(tmp_config, session=session)
    client._wbi_mixin = "x" * 32
    meta = VideoMeta(
        bvid="BV1GJ411x7h7",
        aid=1,
        title="线性代数基础",
        uploader="u",
        duration=100,
        source_url="url",
        pages=[PageInfo(page=1, cid=1, part="一", duration=100)],
    )
    result = client.fetch_subtitles(meta, meta.pages[0])
    assert result.found
    assert result.transcript.language == "zh-CN"
    assert "正确" in result.transcript.text
