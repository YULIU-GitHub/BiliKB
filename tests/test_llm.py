from __future__ import annotations

import pytest

from bilikb.errors import LLMError
from bilikb.llm import LLMClient, extract_json_object
from tests.conftest import FakeResponse, FakeSession


def test_extract_json_plain():
    assert extract_json_object('{"a": 1}') == {"a": 1}


def test_extract_json_fenced():
    text = '说明文字\n```json\n{"summary": "课程", "outline": []}\n```\n结束'
    assert extract_json_object(text)["summary"] == "课程"


def test_extract_json_with_prose_and_trailing_comma():
    text = '结果如下：{"a": [1, 2,], "b": {"c": 3,},} 谢谢'
    assert extract_json_object(text) == {"a": [1, 2], "b": {"c": 3}}


def test_extract_json_invalid():
    with pytest.raises(ValueError):
        extract_json_object("没有 JSON")


def test_chat_success(tmp_config, credentials):
    session = FakeSession(
        post_responses={
            "chat/completions": [
                FakeResponse(200, {"choices": [{"message": {"content": "回答内容"}}]})
            ]
        }
    )
    client = LLMClient(tmp_config, credentials, session=session)
    assert client.chat([{"role": "user", "content": "hi"}]) == "回答内容"


def test_chat_retries_429(tmp_config, credentials):
    sleeps = []
    session = FakeSession(
        post_responses={
            "chat/completions": [
                FakeResponse(429, {"error": {"message": "rate limit"}}),
                FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]}),
            ]
        }
    )
    client = LLMClient(tmp_config, credentials, session=session, sleep=sleeps.append)
    assert client.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert sleeps == [1]


def test_chat_error_does_not_leak_key(tmp_config, credentials):
    session = FakeSession(
        post_responses={"chat/completions": [FakeResponse(401, {"error": {"message": "invalid api key"}})]}
    )
    client = LLMClient(tmp_config, credentials, session=session)
    with pytest.raises(LLMError) as info:
        client.chat([{"role": "user", "content": "hi"}])
    assert "test-api-key" not in str(info.value)
    assert "401" in str(info.value)


def test_chat_json_retries_bad_json(tmp_config, credentials):
    session = FakeSession(
        post_responses={
            "chat/completions": [
                FakeResponse(200, {"choices": [{"message": {"content": "不是 JSON"}}]}),
                FakeResponse(200, {"choices": [{"message": {"content": '{"ok": true}'}}]}),
            ]
        }
    )
    client = LLMClient(tmp_config, credentials, session=session)
    assert client.chat_json([{"role": "user", "content": "hi"}]) == {"ok": True}


def test_chat_json_failure(tmp_config, credentials):
    session = FakeSession(
        post_responses={
            "chat/completions": [
                FakeResponse(200, {"choices": [{"message": {"content": "不是 JSON"}}]})
            ]
        }
    )
    client = LLMClient(tmp_config, credentials, session=session)
    with pytest.raises(LLMError):
        client.chat_json([{"role": "user", "content": "hi"}])
