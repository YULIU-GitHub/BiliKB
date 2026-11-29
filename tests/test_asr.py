from __future__ import annotations

import json

import pytest

from bilikb.asr import ParaformerClient
from bilikb.errors import AsrTaskFailed, UploadError
from tests.conftest import FakeResponse, FakeSession

POLICY = {
    "data": {
        "policy": "policy-value",
        "signature": "signature-value",
        "upload_dir": "dashscope/upload",
        "upload_host": "https://upload.example.com",
        "oss_access_key_id": "OSSAK123",
        "x_oss_object_acl": "private",
        "x_oss_forbid_overwrite": "true",
    }
}

RESULT = {
    "transcripts": [
        {
            "sentences": [
                {"begin_time": 0, "end_time": 1500, "text": "大家好"},
                {"begin_time": 1500, "end_time": 3000, "text": "今天讲行列式"},
            ]
        }
    ]
}


def make_client(tmp_config, credentials, session, sleep=None, monotonic=None):
    return ParaformerClient(
        tmp_config,
        credentials,
        session=session,
        sleep=sleep or (lambda seconds: None),
        monotonic=monotonic or (lambda: 0.0),
    )


def test_transcribe_two_step_upload(tmp_config, credentials, tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"fake-audio-bytes")
    session = FakeSession(
        get_responses={
            "api/v1/uploads": [FakeResponse(200, POLICY)],
            "api/v1/tasks/task-1": [
                FakeResponse(200, {"output": {"task_id": "task-1", "task_status": "RUNNING"}}),
                FakeResponse(
                    200,
                    {
                        "output": {
                            "task_id": "task-1",
                            "task_status": "SUCCEEDED",
                            "results": [
                                {
                                    "subtask_status": "SUCCEEDED",
                                    "transcription_url": "https://result.example.com/transcript.json",
                                }
                            ],
                        }
                    },
                ),
            ],
            "result.example.com": [FakeResponse(200, RESULT)],
        },
        post_responses={
            "upload.example.com": [FakeResponse(200, text="")],
            "audio/asr/transcription": [
                FakeResponse(200, {"output": {"task_id": "task-1", "task_status": "PENDING"}})
            ],
        },
    )
    client = make_client(tmp_config, credentials, session)
    transcript = client.transcribe(audio)
    assert "大家好" in transcript.text
    assert "今天讲行列式" in transcript.text
    assert transcript.source == "paraformer"
    assert transcript.task_id == "task-1"

    upload_calls = [call for call in session.calls if call[0] == "POST" and "upload.example.com" in call[1]]
    assert len(upload_calls) == 1
    upload_kwargs = upload_calls[0][2]
    assert upload_kwargs["data"]["OSSAccessKeyId"] == "OSSAK123"
    assert upload_kwargs["data"]["key"].startswith("dashscope/upload/")

    submit_calls = [call for call in session.calls if call[0] == "POST" and "audio/asr/transcription" in call[1]]
    assert len(submit_calls) == 1
    headers = submit_calls[0][2]["headers"]
    assert headers["X-DashScope-OssResourceResolve"] == "enable"
    assert headers["X-DashScope-Async"] == "enable"
    body = json.loads(submit_calls[0][2]["data"].decode("utf-8"))
    assert body["model"] == "paraformer-v2"
    assert body["input"]["file_urls"][0].startswith("oss://dashscope/upload/")
    assert body["parameters"]["language_hints"] == ["zh", "en"]


def test_upload_retries_with_backoff(tmp_config, credentials, tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"fake-audio")
    sleeps = []
    session = FakeSession(
        get_responses={"api/v1/uploads": [FakeResponse(200, POLICY)]},
        post_responses={
            "upload.example.com": [
                FakeResponse(500, text="server error 1"),
                FakeResponse(500, text="server error 2"),
                FakeResponse(200, text=""),
            ]
        },
    )
    client = make_client(tmp_config, credentials, session, sleep=sleeps.append)
    oss_url = client.upload_audio(audio)
    assert oss_url.startswith("oss://dashscope/upload/")
    assert sleeps == [1, 2]
    assert len([call for call in session.calls if call[0] == "POST"]) == 3


def test_upload_failure_after_retries(tmp_config, credentials, tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"fake-audio")
    sleeps = []
    session = FakeSession(
        get_responses={"api/v1/uploads": [FakeResponse(200, POLICY)]},
        post_responses={"upload.example.com": [FakeResponse(500, text="boom")]},
    )
    client = make_client(tmp_config, credentials, session, sleep=sleeps.append)
    with pytest.raises(UploadError) as info:
        client.upload_audio(audio)
    message = str(info.value)
    assert "临时存储不可用" in message
    assert "test-api-key" not in message
    assert sleeps == [1, 2]


def test_task_failed(tmp_config, credentials, tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"fake-audio")
    session = FakeSession(
        get_responses={
            "api/v1/uploads": [FakeResponse(200, POLICY)],
            "api/v1/tasks/task-1": [
                FakeResponse(
                    200,
                    {
                        "output": {
                            "task_id": "task-1",
                            "task_status": "FAILED",
                            "code": "InvalidFile",
                            "message": "file invalid",
                        }
                    },
                )
            ],
        },
        post_responses={
            "upload.example.com": [FakeResponse(200, text="")],
            "audio/asr/transcription": [FakeResponse(200, {"output": {"task_id": "task-1"}})],
        },
    )
    client = make_client(tmp_config, credentials, session)
    with pytest.raises(AsrTaskFailed) as info:
        client.transcribe(audio)
    assert "InvalidFile" in str(info.value)
    assert "test-api-key" not in str(info.value)


def test_poll_timeout(tmp_config, credentials, tmp_path):
    audio = tmp_path / "audio.m4a"
    audio.write_bytes(b"fake-audio")
    clock = [0.0]
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    session = FakeSession(
        get_responses={
            "api/v1/uploads": [FakeResponse(200, POLICY)],
            "api/v1/tasks/task-1": [
                FakeResponse(200, {"output": {"task_id": "task-1", "task_status": "RUNNING"}})
            ],
        },
        post_responses={
            "upload.example.com": [FakeResponse(200, text="")],
            "audio/asr/transcription": [FakeResponse(200, {"output": {"task_id": "task-1"}})],
        },
    )
    client = make_client(tmp_config, credentials, session, sleep=sleep, monotonic=lambda: clock[0])
    with pytest.raises(AsrTaskFailed) as info:
        client.transcribe(audio)
    assert "TIMEOUT" in str(info.value)
    assert sleeps == [1, 1, 1, 1, 1]


def test_missing_audio(tmp_config, credentials, tmp_path):
    client = make_client(tmp_config, credentials, FakeSession())
    with pytest.raises(UploadError):
        client.upload_audio(tmp_path / "nope.m4a")
