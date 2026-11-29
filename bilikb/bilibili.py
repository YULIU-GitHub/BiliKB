"""M1：B 站链接解析、元数据、字幕与音频下载。"""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from .errors import AudioDownloadError, BilibiliError, ConfigError, SubtitleError, UnsupportedUrlError
from .models import PageInfo, SubtitleProbe, SubtitleResult, Transcript, VideoMeta
from .security import REDACTOR
from .subtitles import decode_subtitle_bytes, parse_subtitle
from .utils import format_duration

_BV_RE = re.compile(r"(?<![0-9A-Za-z])(BV[0-9A-Za-z]{10})(?![0-9A-Za-z])")
_AV_RE = re.compile(r"(?<![0-9A-Za-z])av(\d+)(?![0-9A-Za-z])", re.IGNORECASE)
_SHORT_HOSTS = {"b23.tv", "bili2233.cn", "bili23.cn"}
_ALLOWED_HOSTS = {
    "bilibili.com",
    "www.bilibili.com",
    "m.bilibili.com",
    "player.bilibili.com",
    "b23.tv",
    "bili2233.cn",
    "bili23.cn",
}
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
)


class _SilentYTDLPLogger:
    """吞掉 yt-dlp 的弃用提示，异常仍通过 DownloadError 抛出。"""

    def debug(self, message):
        pass

    def info(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


_YTDLP_LOGGER = _SilentYTDLPLogger()

_WBI_MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40, 61,
    26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36,
    20, 34, 44, 52,
]


@dataclass
class BilibiliRef:
    bvid: Optional[str]
    aid: Optional[int]
    page: int
    source_url: str
    explicit_page: bool = False

    @property
    def key(self) -> str:
        return self.bvid or (f"av{self.aid}" if self.aid else "")

    def page_url(self, page: int) -> str:
        base = f"https://www.bilibili.com/video/{self.key}"
        return f"{base}?p={page}" if page > 1 else base

    def course_id(self, page: int) -> str:
        base = self.bvid or f"av{self.aid}"
        return base if page <= 1 else f"{base}_p{page}"


@dataclass
class AudioFile:
    path: Path
    size_bytes: int
    ext: str
    duration_sec: int = 0


def _extract_page(url: str) -> int:
    try:
        query = parse_qs(urlparse(url).query)
        raw = (query.get("p") or ["1"])[0]
        page = int(raw)
        return max(1, page)
    except (TypeError, ValueError):
        return 1


def resolve_short_url(url: str, session: Optional[requests.Session] = None) -> str:
    parsed = urlparse(url if "://" in url else "https://" + url)
    if parsed.netloc.lower() not in _SHORT_HOSTS:
        return url
    http = session or requests.Session()
    try:
        response = http.get(url, headers={"User-Agent": _USER_AGENT}, timeout=15, allow_redirects=True)
        final = response.url
        if final and "bilibili.com" in final:
            return final
    except requests.RequestException:
        pass
    return url


def parse_bilibili_url(url: str, *, session: Optional[requests.Session] = None) -> BilibiliRef:
    """解析 BV/av、单 P/多 P、b23 短链。"""
    if not url or not str(url).strip():
        raise UnsupportedUrlError("B 站链接为空。")
    original = str(url).strip()
    text = original
    # 允许直接粘贴裸 BV 号 / av 号。
    bare_bv = re.fullmatch(r"(BV[0-9A-Za-z]{10})", text)
    if bare_bv:
        return BilibiliRef(bvid=bare_bv.group(1), aid=None, page=1, source_url=text)
    bare_av = re.fullmatch(r"av(\d+)", text, re.IGNORECASE)
    if bare_av:
        return BilibiliRef(bvid=None, aid=int(bare_av.group(1)), page=1, source_url=text)

    if "b23.tv" in text or "bili2233" in text or "bili23" in text:
        text = resolve_short_url(text, session=session)

    parsed = urlparse(text if "://" in text else "https://" + text)
    host = (parsed.netloc or "").lower().split(":")[0]
    if host and host not in _ALLOWED_HOSTS and not host.endswith(".bilibili.com"):
        raise UnsupportedUrlError("只支持 bilibili.com / b23.tv 的 B 站视频链接。")

    query = parse_qs(urlparse(text).query)
    explicit_page = "p" in query
    bvid_match = _BV_RE.search(text)
    av_match = _AV_RE.search(text)
    if bvid_match:
        bvid = bvid_match.group(1)
        return BilibiliRef(
            bvid=bvid, aid=None, page=_extract_page(text), source_url=text, explicit_page=explicit_page
        )
    if av_match:
        return BilibiliRef(
            bvid=None,
            aid=int(av_match.group(1)),
            page=_extract_page(text),
            source_url=text,
            explicit_page=explicit_page,
        )
    raise UnsupportedUrlError("未能从链接中识别 BV 号或 av 号，请检查链接是否为 B 站视频页。")


def extract_bilibili_url(text: str) -> Optional[str]:
    """从一段聊天文本中提取第一个 B 站链接。"""
    if not text:
        return None
    match = re.search(r"https?://(?:b23\.tv|bili2233\.cn|bili23\.cn|(?:www\.|m\.)?bilibili\.com)/\S+", text)
    if match:
        return match.group(0).rstrip("，。；;、)）]】")
    match = re.search(r"(?<![0-9A-Za-z])(BV[0-9A-Za-z]{10})(?![0-9A-Za-z])", text)
    if match:
        return match.group(1)
    return None


class BilibiliClient:
    def __init__(self, config, *, session: Optional[requests.Session] = None):
        self.config = config
        self.session = session or requests.Session()
        self._cookies_loaded = False
        self._wbi_mixin: Optional[str] = None
        self.session.headers.update(
            {
                "User-Agent": _USER_AGENT,
                "Referer": "https://www.bilibili.com/",
                "Accept": "application/json, text/plain, */*",
            }
        )

    def _api_get(self, url: str, params: Dict[str, Any]) -> Dict[str, Any]:
        try:
            response = self.session.get(url, params=params, timeout=20)
        except requests.RequestException as exc:
            raise BilibiliError(f"访问 B 站接口失败：{exc}")
        if response.status_code != 200:
            raise BilibiliError(f"B 站接口返回 HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError:
            raise BilibiliError("B 站接口返回的不是合法 JSON")
        code = payload.get("code")
        if code != 0:
            message = payload.get("message") or "未知错误"
            raise BilibiliError(f"B 站接口错误（code={code}）：{message}", bili_code=code)
        return payload.get("data") or {}

    def fetch_meta(self, ref: BilibiliRef) -> VideoMeta:
        params: Dict[str, Any] = {"bvid": ref.bvid} if ref.bvid else {"aid": ref.aid}
        data = self._api_get("https://api.bilibili.com/x/web-interface/view", params)
        pages: List[PageInfo] = []
        for item in data.get("pages") or []:
            pages.append(
                PageInfo(
                    page=int(item.get("page") or 1),
                    cid=int(item.get("cid") or 0),
                    part=str(item.get("part") or ""),
                    duration=int(item.get("duration") or 0),
                )
            )
        bvid = str(data.get("bvid") or ref.bvid or "")
        if not bvid:
            raise BilibiliError("B 站接口未返回 BV 号")
        if not pages:
            pages = [
                PageInfo(
                    page=1,
                    cid=int(data.get("cid") or 0),
                    part=str(data.get("title") or ""),
                    duration=int(data.get("duration") or 0),
                )
            ]
        owner = data.get("owner") or {}
        return VideoMeta(
            bvid=bvid,
            aid=int(data.get("aid") or 0) or None,
            title=str(data.get("title") or bvid),
            uploader=str(owner.get("name") or ""),
            duration=int(data.get("duration") or 0),
            source_url=ref.source_url,
            pages=pages,
            cover=str(data.get("pic") or ""),
            pubdate=data.get("pubdate"),
            raw=data,
        )

    def select_pages(self, meta: VideoMeta, ref: BilibiliRef) -> Tuple[List[PageInfo], str]:
        """返回要处理的分 P 列表与提示信息。"""
        if ref.explicit_page or ref.page > 1:
            page = meta.page(ref.page)
            if not page:
                raise BilibiliError(f"视频只有 {len(meta.pages)} 个分 P，找不到 P{ref.page}")
            return [page], ""
        if len(meta.pages) <= 1:
            return meta.pages[:1], ""
        max_pages = max(1, int(self.config.bilibili.max_pages))
        selected = meta.pages[:max_pages]
        note = ""
        if len(meta.pages) > max_pages:
            note = f"该视频共 {len(meta.pages)} 个分 P，本次只处理前 {max_pages} 个（可在 config.yaml 调整 max_pages）。"
        return selected, note

    def _cookie_path(self) -> Optional[str]:
        raw = (self.config.bilibili.cookies_file or "").strip()
        if not raw:
            return None
        path = Path(raw).expanduser()
        if not path.exists():
            return None
        return str(path)

    def _load_cookies(self) -> None:
        """把 Netscape cookies.txt 载入 requests Session；不记录任何值。"""
        if self._cookies_loaded:
            return
        self._cookies_loaded = True
        path = self._cookie_path()
        if not path:
            return
        try:
            lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        cookies: Dict[str, str] = {}
        for line in lines:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7 and parts[5]:
                cookies[parts[5]] = parts[6]
        if cookies:
            self.session.cookies.update(cookies)

    @staticmethod
    def _is_official_track(item: Dict[str, Any]) -> bool:
        lan = str(item.get("lan") or "").lower()
        try:
            track_type = int(item.get("type"))
        except (TypeError, ValueError):
            track_type = None
        return track_type == 0 or (track_type != 1 and not lan.startswith("ai-"))

    def _get_wbi_mixin(self) -> Optional[str]:
        if self._wbi_mixin:
            return self._wbi_mixin
        self._load_cookies()
        try:
            response = self.session.get("https://api.bilibili.com/x/web-interface/nav", timeout=20)
            payload = response.json()
        except (requests.RequestException, ValueError):
            return None
        data = payload.get("data") or {}
        wbi = data.get("wbi_img") or {}
        img_url = str(wbi.get("img_url") or "")
        sub_url = str(wbi.get("sub_url") or "")
        if not img_url or not sub_url:
            return None
        img_key = img_url.rsplit("/", 1)[-1].split(".")[0]
        sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0]
        raw = img_key + sub_key
        if len(raw) < 64:
            return None
        mixin = "".join(raw[index] for index in _WBI_MIXIN_TAB)[:32]
        self._wbi_mixin = mixin
        return mixin

    def _wbi_signed_params(self, params: Dict[str, Any]) -> Optional[Dict[str, str]]:
        mixin = self._get_wbi_mixin()
        if not mixin:
            return None
        signed = {key: re.sub(r"[!'()*]", "", str(value)) for key, value in params.items()}
        signed["wts"] = str(int(time.time()))
        query = urlencode(sorted(signed.items()))
        signed["w_rid"] = hashlib.md5((query + mixin).encode("utf-8")).hexdigest()
        return signed

    def _fetch_subtitle_items(
        self, meta: VideoMeta, page: PageInfo, *, attempts: int = 3
    ) -> Tuple[List[Dict[str, Any]], bool, str]:
        """返回字幕 track 列表、是否需要登录、失败原因。不下载字幕正文。"""
        self._load_cookies()
        items: List[Dict[str, Any]] = []
        login_required = False
        last_error = ""
        for _attempt in range(max(1, attempts)):
            signed = self._wbi_signed_params({"bvid": meta.bvid, "cid": page.cid})
            endpoint = (
                "https://api.bilibili.com/x/player/wbi/v2"
                if signed
                else "https://api.bilibili.com/x/player/v2"
            )
            try:
                response = self.session.get(
                    endpoint,
                    params=signed or {"bvid": meta.bvid, "cid": page.cid},
                    timeout=20,
                )
            except requests.RequestException as exc:
                last_error = REDACTOR.redact(f"字幕接口请求失败：{exc}")
                # WBI 失败时下一次退回未签名接口。
                self._wbi_mixin = None
                continue
            if response.status_code != 200:
                last_error = f"字幕接口返回 HTTP {response.status_code}"
                continue
            try:
                payload = response.json()
            except ValueError:
                last_error = "字幕接口返回的不是合法 JSON"
                continue
            code = payload.get("code")
            if code != 0:
                last_error = f"字幕接口错误（code={code}）：{payload.get('message') or ''}"
                continue
            data = payload.get("data") or {}
            login_required = login_required or bool(data.get("need_login_subtitle"))
            subtitle = data.get("subtitle") or {}
            batch = subtitle.get("subtitles") or []
            items.extend(batch)
            if any(
                self._is_official_track(item) and (item.get("subtitle_url") or item.get("url"))
                for item in batch
            ):
                break
        return items, login_required, last_error

    def probe_subtitle(self, meta: VideoMeta, page: PageInfo) -> SubtitleProbe:
        """轻量探测字幕状态，供 UI 解析预览使用（不下载正文）。"""
        items, login_required, reason = self._fetch_subtitle_items(meta, page, attempts=1)
        usable = [item for item in items if item.get("subtitle_url") or item.get("url")]
        official = [item for item in usable if self._is_official_track(item)]
        ai = [item for item in usable if str(item.get("lan") or "").lower().startswith("ai-")]
        if official:
            language = self._choose_language([str(item.get("lan") or "") for item in official]) or ""
            return SubtitleProbe("official", language, "")
        if ai:
            language = self._choose_language([str(item.get("lan") or "") for item in ai]) or ""
            return SubtitleProbe("ai", language, "")
        if login_required:
            return SubtitleProbe("login_required", "", "需要登录 cookies")
        return SubtitleProbe("none", "", reason or "无可用字幕")

    def _fetch_subtitles_api(self, meta: VideoMeta, page: PageInfo) -> SubtitleResult:
        """B 站字幕接口：/x/player/wbi/v2，登录后可见官方/AI 字幕。"""
        items, login_required, last_error = self._fetch_subtitle_items(meta, page, attempts=3)
        if not items:
            if login_required:
                return SubtitleResult(reason="字幕需要登录（请配置 bilibili.cookies_file）", login_required=True)
            return SubtitleResult(reason=last_error or "该视频没有可用字幕")

        # 某些语言条目只有元数据、没有下载地址（例如 zh-Hans 缺 URL）。
        usable = [item for item in items if item.get("subtitle_url") or item.get("url")]
        official = [item for item in usable if self._is_official_track(item)]
        pool = official or usable
        if not pool:
            return SubtitleResult(reason="字幕列表存在但没有可下载地址")

        preference = [str(item).lower() for item in (self.config.bilibili.prefer_subtitle_lang or [])]

        def rank(track: Dict[str, Any]) -> int:
            language = str(track.get("lan") or "").lower()
            for index, preferred in enumerate(preference):
                if language == preferred:
                    return index
            return len(preference)

        duration = float(page.duration or meta.duration or 0)
        best_transcript: Optional[Transcript] = None
        best_coverage = -1.0
        download_error = ""
        for track in sorted(pool, key=rank):
            language = str(track.get("lan") or "")
            url = str(track.get("subtitle_url") or track.get("url"))
            if url.startswith("//"):
                url = "https:" + url
            try:
                sub_response = self.session.get(
                    url,
                    headers={"Referer": "https://www.bilibili.com/", "User-Agent": _USER_AGENT},
                    timeout=30,
                )
            except requests.RequestException as exc:
                download_error = REDACTOR.redact(f"字幕下载失败：{exc}")
                continue
            if sub_response.status_code != 200:
                download_error = f"字幕下载失败：HTTP {sub_response.status_code}"
                continue
            text = decode_subtitle_bytes(sub_response.content)
            transcript = parse_subtitle(text, fmt="json", source="subtitle", language=language)
            if not transcript.text:
                continue
            coverage = 1.0
            if duration > 0 and transcript.segments:
                coverage = max((segment.end for segment in transcript.segments), default=0.0) / duration
            # 同一视频可能同时存在正确/错配的官方字幕；用时间轴覆盖率挑更完整的一条。
            if coverage > best_coverage + 0.02:
                best_transcript = transcript
                best_coverage = coverage
            if coverage >= 0.9:
                break
        if best_transcript is None:
            return SubtitleResult(reason=download_error or "字幕文件为空")
        return SubtitleResult(transcript=best_transcript)

    def _ytdlp_options(self) -> Dict[str, Any]:
        options: Dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "socket_timeout": 30,
            "retries": 2,
            "extract_flat": False,
            "logger": _YTDLP_LOGGER,
        }
        cookie = self._cookie_path()
        if cookie:
            options["cookiefile"] = cookie
        return options

    def fetch_subtitles(self, meta: VideoMeta, page: PageInfo) -> SubtitleResult:
        """优先官方/AI 字幕；失败时返回原因，由上层回退到音频转写。"""
        api_result = self._fetch_subtitles_api(meta, page)
        if api_result.found:
            return api_result
        api_reason = api_result.reason

        try:
            from yt_dlp import YoutubeDL
            from yt_dlp.utils import DownloadError
        except ImportError:  # pragma: no cover - 依赖缺失
            return SubtitleResult(reason=api_reason or "未安装 yt-dlp，无法获取字幕")

        url = f"https://www.bilibili.com/video/{meta.bvid}" + (f"?p={page.page}" if page.page > 1 else "")
        try:
            with YoutubeDL(self._ytdlp_options()) as ydl:
                info = ydl.extract_info(url, download=False)
        except DownloadError as exc:
            return SubtitleResult(reason=api_reason or REDACTOR.redact(f"字幕探测失败：{exc}"))
        except Exception as exc:  # pragma: no cover - 防御
            return SubtitleResult(reason=api_reason or REDACTOR.redact(f"字幕探测异常：{exc}"))

        manual = info.get("subtitles") or {}
        automatic = info.get("automatic_captions") or {}
        tracks: Dict[str, List[Dict[str, Any]]] = {}
        for language, formats in list(automatic.items()) + list(manual.items()):
            if formats:
                tracks[str(language)] = list(formats)
        if not tracks:
            return SubtitleResult(reason=api_reason or "未找到可用字幕（可能需要登录，配置 bilibili.cookies_file）")

        language = self._choose_language(tracks.keys())
        if not language:
            return SubtitleResult(reason="没有符合语言优先级的中文字幕")
        track = self._choose_track(tracks[language])
        if not track:
            return SubtitleResult(reason=f"字幕 {language} 没有可下载的格式")

        try:
            response = self.session.get(
                track["url"],
                headers=dict(info.get("http_headers") or {}),
                timeout=30,
            )
        except requests.RequestException as exc:
            raise SubtitleError(f"字幕下载失败：{exc}")
        if response.status_code != 200:
            raise SubtitleError(f"字幕下载失败：HTTP {response.status_code}")
        text = decode_subtitle_bytes(response.content)
        fmt = str(track.get("ext") or "")
        transcript = parse_subtitle(text, fmt=fmt, source="subtitle", language=language)
        if not transcript.text:
            return SubtitleResult(reason="字幕文件为空")
        return SubtitleResult(transcript=transcript, reason="")

    def _choose_language(self, languages) -> Optional[str]:
        available = list(languages)
        preferences = list(self.config.bilibili.prefer_subtitle_lang or [])
        for preferred in preferences:
            for language in available:
                if language.lower() == preferred.lower():
                    return language
        for language in available:
            if language.lower().startswith("ai-"):
                return language
        for language in available:
            if "zh" in language.lower() or "中文" in language:
                return language
        return available[0] if available else None

    @staticmethod
    def _choose_track(formats: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        preferred_exts = ("json3", "json", "vtt", "srt", "ass")
        for ext in preferred_exts:
            for item in formats:
                if str(item.get("ext", "")).lower() == ext and item.get("url"):
                    return item
        for item in formats:
            if item.get("url"):
                return item
        return None

    def download_audio(
        self,
        meta: VideoMeta,
        page: PageInfo,
        dest_dir: Path,
        *,
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
        force: bool = False,
    ) -> AudioFile:
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        existing = sorted(dest_dir.glob(f"{meta.bvid}_p{page.page}.*"))
        if not force and existing:
            candidate = existing[0]
            if candidate.is_file() and candidate.stat().st_size > 1024:
                return AudioFile(
                    path=candidate,
                    size_bytes=candidate.stat().st_size,
                    ext=candidate.suffix.lstrip("."),
                    duration_sec=page.duration,
                )

        try:
            from yt_dlp import YoutubeDL
            from yt_dlp.utils import DownloadError
        except ImportError:  # pragma: no cover
            raise AudioDownloadError("未安装 yt-dlp，无法下载音频")

        url = f"https://www.bilibili.com/video/{meta.bvid}" + (f"?p={page.page}" if page.page > 1 else "")
        options: Dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best",
            "outtmpl": str(dest_dir / f"{meta.bvid}_p{page.page}.%(ext)s"),
            "socket_timeout": 30,
            "retries": 3,
            "overwrites": bool(force),
            "logger": _YTDLP_LOGGER,
        }
        cookie = self._cookie_path()
        if cookie:
            options["cookiefile"] = cookie
        if progress_cb:
            options["progress_hooks"] = [progress_cb]

        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
        except DownloadError as exc:
            raise AudioDownloadError(REDACTOR.redact(f"音频下载失败：{exc}"))
        except Exception as exc:  # pragma: no cover
            raise AudioDownloadError(REDACTOR.redact(f"音频下载异常：{exc}"))

        filepath = ""
        requested = info.get("requested_downloads") or []
        if requested and requested[0].get("filepath"):
            filepath = requested[0]["filepath"]
        if not filepath:
            candidates = sorted(dest_dir.glob(f"{meta.bvid}_p{page.page}.*"))
            if candidates:
                filepath = str(candidates[0])
        path = Path(filepath)
        if not path.exists() or path.stat().st_size <= 0:
            raise AudioDownloadError("音频下载完成但文件不存在或为空")
        return AudioFile(
            path=path,
            size_bytes=path.stat().st_size,
            ext=path.suffix.lstrip("."),
            duration_sec=page.duration,
        )


def describe_video(meta: VideoMeta) -> str:
    return (
        f"《{meta.title}》 UP主：{meta.uploader or '未知'}，"
        f"时长 {format_duration(meta.duration)}，共 {len(meta.pages)} P"
    )
