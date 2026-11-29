#!/usr/bin/env python
"""B 站链路探测：元数据 / 字幕 / 音频下载，不调用 LLM。

用法：
    .venv\\Scripts\\python.exe scripts\\bilibili_probe.py "https://www.bilibili.com/video/BV..."
    .venv\\Scripts\\python.exe scripts\\bilibili_probe.py BV... --download-audio
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bilikb.bilibili import BilibiliClient, parse_bilibili_url  # noqa: E402
from bilikb.config import load_config  # noqa: E402
from bilikb.errors import BiliKBError  # noqa: E402
from bilikb.utils import ensure_utf8_console, format_duration  # noqa: E402


def main() -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser(description="B 站链路探测")
    parser.add_argument("url")
    parser.add_argument("--config", default="")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--download-audio", action="store_true")
    args = parser.parse_args()

    config = load_config(Path(args.config) if args.config else None)
    client = BilibiliClient(config)
    try:
        ref = parse_bilibili_url(args.url, session=client.session)
        ref.page = max(1, args.page)
        meta = client.fetch_meta(ref)
        print(f"标题：{meta.title}")
        print(f"BV：{meta.bvid}｜UP 主：{meta.uploader}｜时长：{format_duration(meta.duration)}")
        print(f"分 P 数：{len(meta.pages)}")
        page = meta.page(ref.page) or meta.pages[0]
        print(f"目标分 P：P{page.page} {page.part}（cid={page.cid}）")
        result = client.fetch_subtitles(meta, page)
        if result.found:
            transcript = result.transcript
            print(f"字幕：可用（{transcript.language}，{len(transcript.text)} 字，{len(transcript.segments)} 句）")
            print("字幕预览：" + transcript.text[:200].replace("\n", " "))
        else:
            print(f"字幕：不可用（{result.reason}）")
        if args.download_audio:
            audio = client.download_audio(meta, page, Path(config.bilibili.audio_download_dir))
            print(f"音频：{audio.path}（{audio.size_bytes} 字节）")
        return 0
    except BiliKBError as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
