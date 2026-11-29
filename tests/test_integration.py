from __future__ import annotations

import os
from pathlib import Path

import pytest

from bilikb.bilibili import BilibiliClient, parse_bilibili_url
from bilikb.config import load_config
from bilikb.security import load_credentials

pytestmark = pytest.mark.integration


def integration_enabled() -> bool:
    return os.environ.get("BILIKB_RUN_INTEGRATION", "").strip() in ("1", "true", "yes")


@pytest.mark.skipif(not integration_enabled(), reason="set BILIKB_RUN_INTEGRATION=1")
def test_bilibili_metadata_live():
    config = load_config()
    client = BilibiliClient(config)
    ref = parse_bilibili_url("https://www.bilibili.com/video/BV1GJ411x7h7", session=client.session)
    meta = client.fetch_meta(ref)
    assert meta.bvid == "BV1GJ411x7h7"
    assert meta.title
    assert meta.pages


@pytest.mark.skipif(not integration_enabled(), reason="set BILIKB_RUN_INTEGRATION=1")
@pytest.mark.skipif(
    os.environ.get("BILIKB_RUN_ASR", "").strip() not in ("1", "true", "yes"),
    reason="set BILIKB_RUN_ASR=1 and credentials",
)
def test_paraformer_sample_live(tmp_path):
    import requests

    from bilikb.asr import ParaformerClient

    config = load_config()
    credentials = load_credentials(config.asr.api_key_env, config.asr.workspace_id_env)
    audio = tmp_path / "sample.wav"
    response = requests.get(
        "https://dashscope.oss-cn-beijing.aliyuncs.com/samples/audio/paraformer/hello_world_female2.wav",
        timeout=60,
    )
    response.raise_for_status()
    audio.write_bytes(response.content)
    client = ParaformerClient(config, credentials)
    transcript = client.transcribe(audio)
    assert transcript.text.strip()
    assert transcript.task_id
    assert transcript.source == "paraformer"
