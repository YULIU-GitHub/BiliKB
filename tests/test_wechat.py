from __future__ import annotations

from bilikb.wechat import WeChatDelivery, build_notification, segment_text
from tests.conftest import FakeResponse, FakeSession


def test_segment_short():
    assert segment_text("你好", 1800) == ["你好"]


def test_segment_long_paragraph():
    text = "这是一句测试。" * 400
    segments = segment_text(text, 1800)
    assert len(segments) > 1
    assert all(len(segment) <= 1800 for segment in segments)
    assert "".join(segments).count("测试") == 400


def test_segment_hard_cut():
    text = "a" * 5000
    segments = segment_text(text, 1800)
    assert all(len(segment) <= 1800 for segment in segments)
    assert "".join(segments) == text


def test_segment_paragraphs():
    text = "\n".join(["段落" * 400 for _ in range(3)])
    segments = segment_text(text, 1000)
    assert all(len(segment) <= 1000 for segment in segments)
    assert len(segments) >= 3


def test_delivery_not_configured(tmp_config, monkeypatch):
    tmp_config.wechat.enabled = True
    monkeypatch.setenv("DSH_IM_BOT_ID", "")
    monkeypatch.setenv("DSH_IM_TARGET_ID", "")
    delivery = WeChatDelivery(tmp_config, session=FakeSession())
    assert delivery.configured is False
    result = delivery.send_long("hello")
    assert result.sent is False
    assert result.code == "not-configured"


def test_delivery_success(tmp_config, monkeypatch):
    monkeypatch.setenv("DSH_IM_BOT_ID", "bot_test")
    monkeypatch.setenv("DSH_IM_TARGET_ID", "target_test")
    session = FakeSession(post_responses={"delivery/messages": [FakeResponse(200, {"sent": True})]})
    delivery = WeChatDelivery(tmp_config, session=session)
    assert delivery.configured is True
    result = delivery.send_long("hello")
    assert result.sent is True
    assert result.segments == 1
    payload = session.calls[0][2]["json"]
    assert payload["botId"] == "bot_test"
    assert payload["targetId"] == "target_test"


def test_delivery_http_failure(tmp_config, monkeypatch):
    monkeypatch.setenv("DSH_IM_BOT_ID", "bot_test")
    monkeypatch.setenv("DSH_IM_TARGET_ID", "target_test")
    session = FakeSession(
        post_responses={"delivery/messages": [FakeResponse(404, {"error": {"code": "unknown-target"}})]}
    )
    delivery = WeChatDelivery(tmp_config, session=session)
    result = delivery.send_long("hello")
    assert result.sent is False
    assert "unknown-target" in result.message or "404" in result.message


def test_build_notification():
    text = build_notification(
        ok=True,
        title="线性代数",
        source_url="https://www.bilibili.com/video/BV1test00001",
        course_titles=["线性代数"],
    )
    assert "已写入本地知识库" in text
    assert "BV1test00001" in text
