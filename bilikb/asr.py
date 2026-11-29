"""M2：阿里云百炼临时上传 + Paraformer 录音文件识别。

严格按“显式两步上传”实现：
1. ``GET /api/v1/uploads?action=getPolicy&model=paraformer-v2`` 获取 OSS 直传凭证；
2. 把本地音频 POST 到凭证里的 OSS 地址，得到 ``oss://`` 临时 URL；
3. 提交异步转写任务，Header 携带 ``X-DashScope-OssResourceResolve: enable``；
4. 轮询任务，成功后立刻下载结果并返回，绝不缓存 ``oss://`` URL。
"""

from __future__ import annotations

import json
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import requests

from .errors import AsrError, AsrTaskFailed, UploadError
from .models import Transcript
from .security import Credentials, REDACTOR
from .subtitles import parse_paraformer_result

ASR_SUBMIT_PATH = "/api/v1/services/audio/asr/transcription"
UPLOAD_POLICY_PATH = "/api/v1/uploads"
TASK_PATH = "/api/v1/tasks/{task_id}"


class ParaformerClient:
    def __init__(
        self,
        config,
        credentials: Credentials,
        *,
        session: Optional[requests.Session] = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.config = config.asr
        self._api_key = credentials.api_key
        self._workspace_id = credentials.workspace_id
        self.session = session or requests.Session()
        self._sleep = sleep
        self._monotonic = monotonic

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if self._workspace_id:
            headers["X-DashScope-WorkSpace"] = self._workspace_id
        if extra:
            headers.update(extra)
        return headers

    def _url(self, path: str) -> str:
        return self.config.base_url.rstrip("/") + path

    def _response_json(self, response, action: str) -> Dict[str, Any]:
        if response.status_code != 200:
            detail = ""
            try:
                payload = response.json()
                detail = payload.get("message") or payload.get("code") or ""
            except ValueError:
                detail = (response.text or "")[:300]
            raise AsrError(
                REDACTOR.redact(f"{action}失败：HTTP {response.status_code} {detail}".strip()),
                code="asr-http-error",
            )
        try:
            return response.json()
        except ValueError:
            raise AsrError(f"{action}失败：响应不是合法 JSON")

    # ------------------------------------------------------------------ policy
    def get_policy(self) -> Dict[str, Any]:
        try:
            response = self.session.get(
                self._url(UPLOAD_POLICY_PATH),
                params={"action": "getPolicy", "model": self.config.model},
                headers=self._headers(),
                timeout=self.config.upload_timeout_sec,
            )
        except requests.RequestException as exc:
            raise UploadError(REDACTOR.redact(f"获取百炼临时上传凭证失败：{exc}"))
        payload = self._response_json(response, "获取百炼临时上传凭证")
        data = payload.get("data") or payload
        if not isinstance(data, dict):
            raise UploadError("获取百炼临时上传凭证失败：响应结构异常")
        required = ("policy", "signature", "upload_dir", "upload_host")
        missing = [key for key in required if not data.get(key)]
        if missing:
            raise UploadError("获取百炼临时上传凭证失败：缺少 " + "、".join(missing))
        if not (data.get("oss_access_key_id") or data.get("access_key_id")):
            raise UploadError("获取百炼临时上传凭证失败：缺少 OSS AccessKeyId")
        return data

    def _upload_once(self, policy: Dict[str, Any], audio_path: Path) -> str:
        filename = f"{audio_path.stem}_{uuid.uuid4().hex[:8]}{audio_path.suffix}"
        key = f"{str(policy['upload_dir']).rstrip('/')}/{filename}"
        content_type = mimetypes.guess_type(str(audio_path))[0] or "application/octet-stream"
        data = {
            "OSSAccessKeyId": policy.get("oss_access_key_id") or policy.get("access_key_id"),
            "Signature": policy["signature"],
            "policy": policy["policy"],
            "key": key,
            "success_action_status": "200",
            "x-oss-object-acl": policy.get("x_oss_object_acl", "private"),
            "x-oss-forbid-overwrite": policy.get("x_oss_forbid_overwrite", "true"),
        }
        try:
            with audio_path.open("rb") as handle:
                files = {"file": (filename, handle, content_type)}
                response = self.session.post(
                    policy["upload_host"],
                    data=data,
                    files=files,
                    timeout=self.config.upload_timeout_sec,
                )
        except (OSError, requests.RequestException) as exc:
            raise UploadError(REDACTOR.redact(f"音频上传到百炼临时存储失败：{exc}"))
        if response.status_code not in (200, 201, 204):
            detail = (response.text or "")[:300]
            raise UploadError(
                REDACTOR.redact(f"音频上传到百炼临时存储失败：HTTP {response.status_code} {detail}".strip())
            )
        return f"oss://{key}"

    def upload_audio(self, audio_path: Path) -> str:
        """获取凭证并上传，失败重试 2 次（指数退避 1s、2s）。"""
        audio_path = Path(audio_path)
        if not audio_path.exists() or audio_path.stat().st_size <= 0:
            raise UploadError(f"音频文件不存在或为空：{audio_path}")
        attempts = max(0, int(self.config.upload_retries)) + 1
        last_error: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                policy = self.get_policy()
                return self._upload_once(policy, audio_path)
            except UploadError as exc:
                last_error = exc
                if attempt < attempts - 1:
                    self._sleep(2 ** attempt)
        message = str(last_error) if last_error else "未知错误"
        raise UploadError(f"百炼临时存储不可用，请稍后重试或改用 PC 端（{message}）")

    # ------------------------------------------------------------------ submit
    def submit(self, oss_url: str) -> str:
        body = {
            "model": self.config.model,
            "input": {"file_urls": [oss_url]},
            "parameters": {"language_hints": list(self.config.language_hints or ["zh", "en"])},
        }
        headers = self._headers(
            {
                "X-DashScope-Async": "enable",
                "X-DashScope-OssResourceResolve": "enable",
            }
        )
        try:
            response = self.session.post(
                self._url(ASR_SUBMIT_PATH),
                headers=headers,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                timeout=60,
            )
        except requests.RequestException as exc:
            raise AsrError(REDACTOR.redact(f"提交 Paraformer 任务失败：{exc}"))
        payload = self._response_json(response, "提交 Paraformer 任务")
        output = payload.get("output") or {}
        task_id = output.get("task_id") or payload.get("task_id")
        if not task_id:
            raise AsrError("提交 Paraformer 任务失败：响应中没有 task_id")
        return str(task_id)

    # -------------------------------------------------------------------- poll
    def get_task(self, task_id: str) -> Dict[str, Any]:
        try:
            response = self.session.get(
                self._url(TASK_PATH.format(task_id=task_id)),
                headers=self._headers(),
                timeout=60,
            )
        except requests.RequestException as exc:
            raise AsrError(REDACTOR.redact(f"查询 Paraformer 任务失败：{exc}"))
        return self._response_json(response, "查询 Paraformer 任务")

    def wait(self, task_id: str, progress_cb: Optional[Callable[[str, float], None]] = None) -> Dict[str, Any]:
        started = self._monotonic()
        interval = max(1, int(self.config.poll_interval_sec))
        while True:
            payload = self.get_task(task_id)
            output = payload.get("output") or {}
            status = str(output.get("task_status") or payload.get("task_status") or "UNKNOWN").upper()
            elapsed = self._monotonic() - started
            if progress_cb:
                progress_cb(status, elapsed)
            if status == "SUCCEEDED":
                return payload
            if status in ("FAILED", "CANCELED", "UNKNOWN"):
                code = str(output.get("code") or output.get("task_status") or status)
                message = str(output.get("message") or "转写任务失败")
                raise AsrTaskFailed(task_id, REDACTOR.redact(message), error_code=code)
            if elapsed >= self.config.max_poll_sec:
                raise AsrTaskFailed(task_id, "轮询超时，任务仍未完成", error_code="TIMEOUT")
            self._sleep(interval)

    # ------------------------------------------------------------------ result
    def fetch_result(self, task_payload: Dict[str, Any]) -> Transcript:
        output = task_payload.get("output") or {}
        results = output.get("results") or []
        if not results:
            raise AsrError("Paraformer 任务成功但结果列表为空")
        transcripts: list = []
        for result in results:
            if not isinstance(result, dict):
                continue
            subtask_status = str(result.get("subtask_status") or "").upper()
            if subtask_status == "FAILED":
                code = str(result.get("code") or "SUBTASK_FAILED")
                message = str(result.get("message") or "子任务失败")
                raise AsrTaskFailed(
                    str(output.get("task_id") or ""), REDACTOR.redact(message), error_code=code
                )
            inline = result.get("transcription")
            if isinstance(inline, dict):
                transcripts.append(inline)
                continue
            url = result.get("transcription_url")
            if not url:
                continue
            try:
                response = self.session.get(url, timeout=60)
            except requests.RequestException as exc:
                raise AsrError(REDACTOR.redact(f"下载转写结果失败：{exc}"))
            if response.status_code != 200:
                raise AsrError(f"下载转写结果失败：HTTP {response.status_code}")
            try:
                transcripts.append(response.json())
            except ValueError:
                raise AsrError("下载的转写结果不是合法 JSON")
        if not transcripts:
            raise AsrError("Paraformer 任务成功但没有可用的转写结果")

        merged_segments = []
        merged_text_parts = []
        for data in transcripts:
            transcript = parse_paraformer_result(data)
            if transcript.text:
                merged_text_parts.append(transcript.text)
            merged_segments.extend(transcript.segments)
        if not merged_text_parts and not merged_segments:
            raise AsrError("Paraformer 转写结果为空")
        from .models import Transcript as TranscriptModel

        merged = TranscriptModel(
            text="\n".join(merged_text_parts),
            segments=merged_segments,
            source="paraformer",
            language="zh,en",
            raw_format="paraformer",
        )
        if not merged.text and merged.segments:
            merged.text = "\n".join(segment.text for segment in merged.segments)
        return merged

    # ------------------------------------------------------------------ public
    def transcribe(self, audio_path: Path) -> Transcript:
        oss_url = self.upload_audio(Path(audio_path))
        task_id = self.submit(oss_url)
        payload = self.wait(task_id)
        transcript = self.fetch_result(payload)
        transcript.task_id = task_id
        return transcript
