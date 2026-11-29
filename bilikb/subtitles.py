"""字幕与转写结果解析：VTT / SRT / Bilibili JSON / json3 / Paraformer JSON。"""

from __future__ import annotations

import html
import json
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .models import Transcript, TranscriptSegment

_TAG_RE = re.compile(r"<[^>]+>")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_TIME_RE = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2}):(?P<s>\d{2})(?:[.,](?P<ms>\d{1,3}))?"
)


def decode_subtitle_bytes(data: bytes) -> str:
    if not data:
        return ""
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def parse_timecode(value: str) -> float:
    """支持 ``00:01:02.500`` / ``01:02,500`` / ``62.5``。"""
    if value is None:
        return 0.0
    text = str(value).strip().replace(",", ".")
    match = _TIME_RE.search(text)
    if match:
        hours = int(match.group("h"))
        minutes = int(match.group("m"))
        seconds = int(match.group("s"))
        fraction = match.group("ms") or "0"
        milliseconds = int((fraction + "000")[:3])
        return hours * 3600 + minutes * 60 + seconds + milliseconds / 1000.0
    try:
        return float(text)
    except (TypeError, ValueError):
        return 0.0


def clean_cue_text(text: str) -> str:
    text = _TAG_RE.sub("", text or "")
    text = _ASS_TAG_RE.sub("", text)
    text = text.replace("\\N", " ").replace("\\n", " ")
    text = html.unescape(text)
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return text.strip()


def _add_segment(target: List[TranscriptSegment], start: float, end: float, text: str) -> None:
    text = clean_cue_text(text)
    if not text:
        return
    if target:
        previous = target[-1]
        if previous.text == text:
            previous.end = max(previous.end, end)
            return
        if text.startswith(previous.text) and abs(start - previous.start) < 0.05:
            previous.text = text
            previous.end = max(previous.end, end)
            return
    if end < start:
        end = start
    target.append(TranscriptSegment(start=float(start), end=float(end), text=text))


def parse_vtt(text: str) -> List[TranscriptSegment]:
    segments: List[TranscriptSegment] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    for block in blocks:
        lines = [line for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if lines[0].strip().upper().startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            if lines[0].strip().upper().startswith("WEBVTT") and len(lines) == 1:
                continue
            if lines[0].strip().upper().startswith(("NOTE", "STYLE", "REGION")):
                continue
        time_line = next((line for line in lines if "-->" in line), None)
        if not time_line:
            continue
        left, _, right = time_line.partition("-->")
        start = parse_timecode(left)
        end_text = right.strip().split(" ")[0] if right.strip() else ""
        end = parse_timecode(end_text)
        index = lines.index(time_line)
        cue = " ".join(lines[index + 1 :])
        _add_segment(segments, start, end, cue)
    return segments


def parse_srt(text: str) -> List[TranscriptSegment]:
    segments: List[TranscriptSegment] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    for block in blocks:
        lines = [line for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        time_index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if time_index is None:
            continue
        left, _, right = lines[time_index].partition("-->")
        start = parse_timecode(left)
        end = parse_timecode(right.strip().split(" ")[0] if right.strip() else "")
        cue = " ".join(lines[time_index + 1 :])
        _add_segment(segments, start, end, cue)
    return segments


def parse_ass(text: str) -> List[TranscriptSegment]:
    segments: List[TranscriptSegment] = []
    for line in text.splitlines():
        if not line.lower().startswith("dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) < 10:
            continue
        start = parse_timecode(parts[1])
        end = parse_timecode(parts[2])
        _add_segment(segments, start, end, parts[9])
    return segments


def _segments_from_json(data: Any) -> List[TranscriptSegment]:
    segments: List[TranscriptSegment] = []
    if not isinstance(data, dict):
        return segments

    body = data.get("body")
    if isinstance(body, list):
        for item in body:
            if not isinstance(item, dict):
                continue
            start = item.get("from", item.get("start", 0))
            end = item.get("to", item.get("end", start))
            _add_segment(segments, float(start or 0), float(end or start or 0), str(item.get("content", "")))

    events = data.get("events")
    if isinstance(events, list):
        for event in events:
            if not isinstance(event, dict):
                continue
            start_ms = event.get("tStartMs", 0) or 0
            duration_ms = event.get("dDurationMs", 0) or 0
            pieces = []
            for seg in event.get("segs") or []:
                if isinstance(seg, dict):
                    pieces.append(str(seg.get("utf8", "")))
            _add_segment(segments, float(start_ms) / 1000.0, float(start_ms + duration_ms) / 1000.0, "".join(pieces))

    transcripts = data.get("transcripts")
    if isinstance(transcripts, list):
        for transcript in transcripts:
            if not isinstance(transcript, dict):
                continue
            sentences = transcript.get("sentences")
            if isinstance(sentences, list):
                for sentence in sentences:
                    if not isinstance(sentence, dict):
                        continue
                    start_ms = sentence.get("begin_time", sentence.get("start_time", 0)) or 0
                    end_ms = sentence.get("end_time", start_ms) or start_ms
                    _add_segment(
                        segments,
                        float(start_ms) / 1000.0,
                        float(end_ms) / 1000.0,
                        str(sentence.get("text", "")),
                    )
            elif transcript.get("text"):
                _add_segment(segments, 0.0, 0.0, str(transcript.get("text", "")))

    sentences = data.get("sentences")
    if isinstance(sentences, list) and not segments:
        for sentence in sentences:
            if not isinstance(sentence, dict):
                continue
            start_ms = sentence.get("begin_time", sentence.get("start_time", 0)) or 0
            end_ms = sentence.get("end_time", start_ms) or start_ms
            _add_segment(
                segments,
                float(start_ms) / 1000.0,
                float(end_ms) / 1000.0,
                str(sentence.get("text", "")),
            )

    utterances = data.get("utterances")
    if isinstance(utterances, list) and not segments:
        for utterance in utterances:
            if not isinstance(utterance, dict):
                continue
            start_ms = utterance.get("start_time", utterance.get("begin_time", 0)) or 0
            end_ms = utterance.get("end_time", start_ms) or start_ms
            _add_segment(
                segments,
                float(start_ms) / 1000.0,
                float(end_ms) / 1000.0,
                str(utterance.get("text", "")),
            )
    return segments


def _build_transcript(
    segments: Sequence[TranscriptSegment],
    *,
    source: str,
    language: str,
    raw_format: str,
    fallback_text: str = "",
) -> Transcript:
    segments = list(segments)
    if segments:
        text = "\n".join(segment.text for segment in segments if segment.text)
    else:
        text = (fallback_text or "").strip()
    notes: List[str] = []
    if not text:
        notes.append("字幕缺失")
    elif len(text) < 20:
        notes.append("字幕内容过短")
    if segments and all(segment.start == 0 and segment.end == 0 for segment in segments):
        notes.append("无时间戳")
    return Transcript(
        text=text,
        segments=segments,
        source=source,
        language=language,
        quality_notes=notes,
        raw_format=raw_format,
    )


def parse_subtitle(
    text: str,
    *,
    fmt: str = "",
    source: str = "subtitle",
    language: str = "",
) -> Transcript:
    """自动识别并解析字幕文本。无法识别时按纯文本处理。"""
    text = (text or "").lstrip("\ufeff")
    fmt = (fmt or "").lower().lstrip(".")
    stripped = text.strip()
    if not stripped:
        return _build_transcript([], source=source, language=language, raw_format=fmt or "empty", fallback_text="")

    if fmt in ("json", "json3") or stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except (TypeError, ValueError):
            data = None
        if data is not None:
            segments = _segments_from_json(data)
            return _build_transcript(
                segments,
                source=source,
                language=language,
                raw_format=fmt or "json",
                fallback_text=str(data.get("text", "")) if isinstance(data, dict) else "",
            )
        # JSON 解析失败则继续按文本处理。

    if stripped.upper().startswith("WEBVTT") or re.search(r"-->\s*\d{1,2}:\d{2}:\d{2}[.,]\d{1,3}", text):
        segments = parse_vtt(text) if stripped.upper().startswith("WEBVTT") else parse_srt(text)
        return _build_transcript(segments, source=source, language=language, raw_format=fmt or "vtt")

    if re.search(r"^\s*\[Script Info\]", text, re.IGNORECASE) or "Dialogue:" in text:
        segments = parse_ass(text)
        return _build_transcript(segments, source=source, language=language, raw_format=fmt or "ass")

    if "-->" in text:
        segments = parse_srt(text)
        return _build_transcript(segments, source=source, language=language, raw_format=fmt or "srt")

    return _build_transcript([], source=source, language=language, raw_format=fmt or "txt", fallback_text=stripped)


def parse_paraformer_result(data: Dict[str, Any]) -> Transcript:
    """解析百炼 Paraformer 任务结果（transcription JSON）。"""
    segments = _segments_from_json(data)
    notes: List[str] = []
    if not segments:
        notes.append("转写不完整")
    transcript = _build_transcript(
        segments,
        source="paraformer",
        language="zh,en",
        raw_format="paraformer",
        fallback_text=str(data.get("text", "")),
    )
    transcript.quality_notes.extend([note for note in notes if note not in transcript.quality_notes])
    return transcript


def transcript_from_sentences(
    sentences: Iterable[Dict[str, Any]],
    *,
    source: str = "paraformer",
    language: str = "",
) -> Transcript:
    segments: List[TranscriptSegment] = []
    for sentence in sentences:
        if not isinstance(sentence, dict):
            continue
        start = sentence.get("begin_time", sentence.get("start", 0)) or 0
        end = sentence.get("end_time", sentence.get("end", start)) or start
        text = sentence.get("text", sentence.get("content", ""))
        if "begin_time" in sentence:
            start = float(start) / 1000.0
            end = float(end) / 1000.0
        _add_segment(segments, float(start), float(end), str(text))
    return _build_transcript(segments, source=source, language=language, raw_format="sentences")
