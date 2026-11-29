"""LLM 调用：DashScope OpenAI 兼容接口，带重试与稳健的 JSON 解析。"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Dict, List, Optional

import requests

from .errors import LLMError
from .security import Credentials, REDACTOR


def extract_json_object(text: str) -> Dict[str, Any]:
    """从模型输出中提取第一个完整 JSON 对象。

    兼容 ```json 代码块、前后说明文字、尾随逗号。
    """
    if not text:
        raise ValueError("empty response")
    cleaned = str(text).strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    start = cleaned.find("{")
    if start < 0:
        raise ValueError("no json object")
    depth = 0
    in_string = False
    escaped = False
    end = -1
    for index in range(start, len(cleaned)):
        char = cleaned[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = index
                break
    if end < 0:
        raise ValueError("unbalanced json object")
    candidate = cleaned[start : end + 1]
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        repaired = re.sub(r",\s*([}\]])", r"\1", candidate)
        data = json.loads(repaired)
    if not isinstance(data, dict):
        raise ValueError("json root is not object")
    return data


class LLMClient:
    def __init__(
        self,
        config,
        credentials: Credentials,
        *,
        session: Optional[requests.Session] = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.config = config.llm
        self._api_key = credentials.api_key
        self._workspace_id = credentials.workspace_id
        self.session = session or requests.Session()
        self._sleep = sleep

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._workspace_id:
            headers["X-DashScope-WorkSpace"] = self._workspace_id
        return headers

    def chat(
        self,
        messages: List[Dict[str, str]],
        *,
        max_tokens: int = 2000,
        temperature: Optional[float] = None,
    ) -> str:
        payload = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": max_tokens,
        }
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        attempts = max(1, int(self.config.max_retries))
        last_error = ""
        for attempt in range(attempts):
            try:
                response = self.session.post(
                    url,
                    headers=self._headers(),
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    timeout=self.config.timeout_sec,
                )
            except requests.RequestException as exc:
                last_error = REDACTOR.redact(f"网络错误：{exc}")
                if attempt < attempts - 1:
                    self._sleep(2 ** attempt)
                    continue
                raise LLMError(f"调用大模型失败：{last_error}")

            if response.status_code == 200:
                try:
                    body = response.json()
                except ValueError:
                    raise LLMError("大模型返回的不是合法 JSON")
                choices = body.get("choices") or []
                if not choices:
                    raise LLMError("大模型返回中没有 choices")
                message = choices[0].get("message") or {}
                content = message.get("content")
                if isinstance(content, list):
                    content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
                text = str(content or "").strip()
                if not text:
                    raise LLMError("大模型返回了空内容")
                return text

            detail = self._error_detail(response)
            if response.status_code in (408, 409, 429, 500, 502, 503, 504) and attempt < attempts - 1:
                last_error = f"HTTP {response.status_code} {detail}".strip()
                self._sleep(2 ** attempt)
                continue
            raise LLMError(
                REDACTOR.redact(f"调用大模型失败：HTTP {response.status_code} {detail}".strip()),
                status=response.status_code,
            )
        raise LLMError(REDACTOR.redact(f"调用大模型失败：{last_error}"))

    @staticmethod
    def _error_detail(response) -> str:
        try:
            payload = response.json()
            error = payload.get("error") or {}
            if isinstance(error, dict):
                return str(error.get("message") or error.get("code") or "")[:300]
            return str(error)[:300]
        except ValueError:
            return (response.text or "")[:300]

    def chat_json(
        self,
        messages: List[Dict[str, str]],
        *,
        max_tokens: int = 2400,
        temperature: Optional[float] = None,
        parse_retries: int = 1,
    ) -> Dict[str, Any]:
        last_content = ""
        for attempt in range(max(0, parse_retries) + 1):
            content = self.chat(messages, max_tokens=max_tokens, temperature=temperature)
            last_content = content
            try:
                return extract_json_object(content)
            except (ValueError, json.JSONDecodeError):
                if attempt >= parse_retries:
                    break
                messages = list(messages) + [
                    {
                        "role": "user",
                        "content": "你上一次的输出不是合法 JSON。请只输出一个合法 JSON 对象，不要 Markdown 代码块或解释文字。",
                    }
                ]
                temperature = 0.0
        snippet = (last_content or "")[:300]
        raise LLMError(REDACTOR.redact(f"大模型未返回合法 JSON（片段：{snippet}）"))
