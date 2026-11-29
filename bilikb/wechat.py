"""M5：DSH-IM 微信主动投递与 1800 字分段。

只使用 DSH-IM 官方主动投递 HTTP 接口，不实现任何非官方微信协议。
接口文档：POST {DSH Web URL}/api/dsh-im/delivery/messages
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional

import requests

from .errors import DeliveryError
from .security import REDACTOR, get_env


@dataclass
class DeliveryResult:
    sent: bool
    code: str = ""
    message: str = ""
    segments: int = 0


def segment_text(text: str, limit: int = 1800) -> List[str]:
    """按 1800 字符以内分段，优先段落、再句子、最后硬切。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    limit = max(200, int(limit))
    if len(text) <= limit:
        return [text]

    segments: List[str] = []
    buffer = ""

    def flush() -> None:
        nonlocal buffer
        chunk = buffer.strip("\n")
        if chunk.strip():
            segments.append(chunk)
        buffer = ""

    for paragraph in text.split("\n"):
        candidate = paragraph if not buffer else "\n" + paragraph
        if len(buffer) + len(candidate) <= limit:
            buffer += candidate
            continue
        if buffer:
            flush()
        if len(paragraph) <= limit:
            buffer = paragraph
            continue
        # 单段超长：按句子切。
        sentences = re.split(r"(?<=[。！？!?；;])", paragraph)
        for sentence in sentences:
            if not sentence:
                continue
            if len(buffer) + len(sentence) <= limit:
                buffer += sentence
            else:
                if buffer:
                    flush()
                while len(sentence) > limit:
                    segments.append(sentence[:limit])
                    sentence = sentence[limit:]
                buffer = sentence
    if buffer:
        flush()
    return segments


class WeChatDelivery:
    def __init__(self, config, *, session: Optional[requests.Session] = None):
        self.config = config.wechat
        self.session = session or requests.Session()
        self.base_url = (
            self.config.delivery_base_url
            or (get_env("DSH_WEB_URL") or "").strip().rstrip("/")
            or "http://127.0.0.1:3080"
        )
        self.bot_id = (get_env(self.config.bot_id_env) or "").strip()
        self.target_id = (get_env(self.config.target_id_env) or "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.config.enabled and self.bot_id and self.target_id)

    def describe(self) -> str:
        if not self.config.enabled:
            return "微信通道：已关闭（wechat.enabled=false）"
        if not self.bot_id or not self.target_id:
            return (
                "微信通道：未配置主动投递目标"
                f"（需要环境变量 {self.config.bot_id_env} / {self.config.target_id_env}）"
            )
        return f"微信通道：已配置主动投递（{self.base_url}）"

    def send_text(self, text: str) -> DeliveryResult:
        if not self.config.enabled:
            return DeliveryResult(False, "disabled", "微信通道已关闭")
        if not self.bot_id or not self.target_id:
            return DeliveryResult(False, "not-configured", "未配置 DSH_IM_BOT_ID / DSH_IM_TARGET_ID")
        payload = {"botId": self.bot_id, "targetId": self.target_id, "text": text}
        url = self.base_url + "/api/dsh-im/delivery/messages"
        try:
            response = self.session.post(url, json=payload, timeout=15)
        except requests.RequestException as exc:
            return DeliveryResult(False, "network", REDACTOR.redact(f"投递请求失败：{exc}"))
        if response.status_code != 200:
            detail = ""
            try:
                body = response.json()
                error = body.get("error") or {}
                if isinstance(error, dict):
                    detail = str(error.get("code") or error.get("message") or "")[:200]
                else:
                    detail = str(error)[:200]
            except ValueError:
                detail = (response.text or "")[:200]
            return DeliveryResult(
                False,
                f"http-{response.status_code}",
                REDACTOR.redact(f"投递失败：HTTP {response.status_code} {detail}".strip()),
                1,
            )
        try:
            body = response.json()
        except ValueError:
            body = {}
        if body.get("sent") is True:
            return DeliveryResult(True, "sent", "已发送", 1)
        return DeliveryResult(False, "not-sent", "投递接口未返回 sent=true", 1)

    def send_long(self, text: str) -> DeliveryResult:
        segments = segment_text(text, self.config.segment_max_chars)
        if not segments:
            return DeliveryResult(False, "empty", "没有可发送的内容", 0)
        for index, segment in enumerate(segments, start=1):
            result = self.send_text(segment)
            if not result.sent:
                result.segments = len(segments)
                result.message = f"第 {index}/{len(segments)} 段发送失败：{result.message}"
                return result
        return DeliveryResult(True, "sent", f"已分 {len(segments)} 段发送", len(segments))


def build_notification(
    *,
    ok: bool,
    title: str,
    source_url: str,
    course_titles: Optional[List[str]] = None,
    detail: str = "",
) -> str:
    course_titles = course_titles or []
    if ok:
        lines = ["✅ 课程处理完成，已写入本地知识库", f"《{title}》"]
        if course_titles:
            lines.append("已入库：" + "、".join(f"《{item}》" for item in course_titles[:5]))
            if len(course_titles) > 5:
                lines.append(f"（共 {len(course_titles)} 个分 P）")
        if detail:
            lines.append(detail)
        lines.append(f"来源：{source_url}")
        lines.append("现在可以在微信或 PC 端问我“我学过什么……”")
        return "\n".join(lines)
    lines = ["❌ 课程处理失败", f"来源：{source_url}"]
    if detail:
        lines.append(f"原因：{detail}")
    lines.append("知识库未写入半成品记录。可稍后重试，或改用 PC 端查看详细日志。")
    return "\n".join(lines)
