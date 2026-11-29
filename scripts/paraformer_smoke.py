#!/usr/bin/env python
"""M2 真实联调脚本：本地音频 / 公开音频 URL → 临时上传 → Paraformer → 立即落盘。

用法：
    .venv\\Scripts\\python.exe scripts\\paraformer_smoke.py --audio .\\data\\audio\\demo.m4a
    .venv\\Scripts\\python.exe scripts\\paraformer_smoke.py --url https://example.com/demo.mp3

安全：只从环境变量读取 DASHSCOPE_API_KEY / WORKSPACE_ID，脚本不会打印其值。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from bilikb.asr import ParaformerClient  # noqa: E402
from bilikb.config import load_config  # noqa: E402
from bilikb.errors import BiliKBError, MissingCredentialError  # noqa: E402
from bilikb.security import load_credentials, setup_logging  # noqa: E402
from bilikb.utils import ensure_utf8_console  # noqa: E402


def download(url: str, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"下载音频：{url}")
    response = requests.get(url, timeout=120, stream=True)
    response.raise_for_status()
    with target.open("wb") as handle:
        for chunk in response.iter_content(1024 * 256):
            if chunk:
                handle.write(chunk)
    return target


def main() -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="Paraformer 转写真实联调")
    parser.add_argument("--audio", default="", help="本地音频路径")
    parser.add_argument("--url", default="", help="公开音频 URL")
    parser.add_argument("--config", default="", help="config.yaml 路径")
    parser.add_argument("--keep", action="store_true", help="保留临时下载的音频")
    args = parser.parse_args()

    if not args.audio and not args.url:
        parser.error("请提供 --audio 或 --url")
    if not args.audio and not args.url:
        return 2

    config = load_config(Path(args.config) if args.config else None)
    logger = setup_logging(config.app.log_dir, "INFO", console=True)
    try:
        credentials = load_credentials(config.asr.api_key_env, config.asr.workspace_id_env)
    except MissingCredentialError as exc:
        print(f"凭证缺失：{exc}", file=sys.stderr)
        return 2

    temp_dir = Path(tempfile.mkdtemp(prefix="bilikb-asr-"))
    audio_path = Path(args.audio).expanduser() if args.audio else temp_dir / "input.audio"
    if args.url:
        try:
            download(args.url, audio_path)
        except requests.RequestException as exc:
            print(f"音频下载失败：{exc}", file=sys.stderr)
            return 3
    if not audio_path.exists():
        print(f"音频不存在：{audio_path}", file=sys.stderr)
        return 2

    client = ParaformerClient(config, credentials)
    print(f"音频：{audio_path}（{audio_path.stat().st_size} 字节）")
    print("开始：getPolicy → OSS 直传 → 提交任务 → 轮询 → 下载结果")
    try:
        transcript = client.transcribe(audio_path)
    except BiliKBError as exc:
        print(f"转写失败：{exc}", file=sys.stderr)
        logger.warning("Paraformer 联调失败：%s", exc)
        return 3
    except Exception as exc:  # pragma: no cover
        print(f"未预期错误：{exc}", file=sys.stderr)
        return 3

    output_dir = Path(config.app.data_dir) / "smoke"
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    output = output_dir / f"paraformer-{stamp}.json"
    output.write_text(
        json.dumps(
            {
                "task_id": transcript.task_id,
                "source": transcript.source,
                "language": transcript.language,
                "text": transcript.text,
                "segments": [segment.to_dict() for segment in transcript.segments],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"任务成功：task_id={transcript.task_id}")
    print(f"字数：{len(transcript.text)}，句子数：{len(transcript.segments)}")
    print(f"已立即落盘：{output}")
    print("文本预览：")
    print(transcript.text[:300])
    if not args.keep and not args.audio:
        try:
            audio_path.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
