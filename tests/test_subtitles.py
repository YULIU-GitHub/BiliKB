from __future__ import annotations

from bilikb.subtitles import (
    parse_paraformer_result,
    parse_subtitle,
    parse_timecode,
    transcript_from_sentences,
)

VTT = """WEBVTT

00:00:00.000 --> 00:00:02.500
大家好，<i>今天我们</i>学习行列式。

00:00:02.500 --> 00:00:05.000
行列式可以按行展开。

00:00:05.000 --> 00:00:05.000
行列式可以按行展开。
"""

SRT = """1
00:00:00,000 --> 00:00:02,000
第一句字幕

2
00:00:02,000 --> 00:00:04,500
第二句字幕
"""

BILI_JSON = """{
  "font_size": 0.4,
  "body": [
    {"from": 0.0, "to": 1.5, "content": "第一句"},
    {"from": 1.5, "to": 3.0, "content": "第二句"}
  ]
}"""

JSON3 = """{
  "events": [
    {"tStartMs": 0, "dDurationMs": 1200, "segs": [{"utf8": "hello "}, {"utf8": "world"}]},
    {"tStartMs": 1200, "dDurationMs": 800, "segs": [{"utf8": "第二句"}]}
  ]
}"""

PARAFORMER = """{
  "transcripts": [
    {
      "sentences": [
        {"begin_time": 0, "end_time": 1500, "text": "大家好"},
        {"begin_time": 1500, "end_time": 3000, "text": "今天讲行列式"}
      ]
    }
  ]
}"""


def test_parse_timecode():
    assert parse_timecode("00:00:02.500") == 2.5
    assert parse_timecode("00:01:02,250") == 62.25
    assert parse_timecode("62.5") == 62.5


def test_parse_vtt():
    transcript = parse_subtitle(VTT, fmt="vtt", language="zh-Hans")
    assert transcript.source == "subtitle"
    assert "今天我们学习行列式" in transcript.text
    assert len(transcript.segments) == 2
    assert transcript.segments[0].start == 0
    assert transcript.timestamped_text.startswith("[00:00]")
    assert "<i>" not in transcript.text


def test_parse_srt():
    transcript = parse_subtitle(SRT, fmt="srt")
    assert "第一句字幕" in transcript.text
    assert len(transcript.segments) == 2


def test_parse_bilibili_json():
    transcript = parse_subtitle(BILI_JSON, fmt="json")
    assert transcript.text == "第一句\n第二句"
    assert transcript.segments[1].start == 1.5


def test_parse_json3():
    transcript = parse_subtitle(JSON3, fmt="json3")
    assert "hello world" in transcript.text
    assert "第二句" in transcript.text
    assert len(transcript.segments) == 2


def test_parse_paraformer():
    transcript = parse_paraformer_result(__import__("json").loads(PARAFORMER))
    assert transcript.source == "paraformer"
    assert "今天讲行列式" in transcript.text
    assert transcript.segments[0].start == 0
    assert transcript.segments[1].end == 3.0


def test_parse_plain_text():
    transcript = parse_subtitle("只有一段没有时间戳的文字，长度足够。", fmt="txt")
    assert transcript.text
    assert transcript.segments == []


def test_parse_empty():
    transcript = parse_subtitle("", fmt="vtt")
    assert transcript.text == ""
    assert "字幕缺失" in transcript.quality_notes


def test_transcript_from_sentences():
    transcript = transcript_from_sentences(
        [{"begin_time": 0, "end_time": 1000, "text": "你好"}], source="paraformer"
    )
    assert transcript.text == "你好"
    assert transcript.segments[0].end == 1.0


def test_bad_json_falls_back_to_text():
    transcript = parse_subtitle("{not json", fmt="json")
    assert transcript.text == "{not json"
