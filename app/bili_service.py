"""Bilibili data service wrapper built on bilibili-api-python."""

from __future__ import annotations

import inspect
import json
import os
import re
from typing import Any

HTML_TAG_RE = re.compile(r"<[^>]+>")


def strip_html_tags(text: str | None) -> str:
    """Remove highlight HTML tags returned by Bilibili search results."""
    if not text:
        return ""
    return HTML_TAG_RE.sub("", text).strip()


def normalize_subtitle_url(url: str) -> str:
    """Convert protocol-relative subtitle URLs to HTTPS."""
    cleaned = url.strip()
    if cleaned.startswith("//"):
        return f"https:{cleaned}"
    return cleaned


def compile_transcript(body: list[dict[str, Any]], max_chars: int = 200000) -> str:
    """Compile subtitle segments into plain transcript text with length cap."""
    lines = [str(item.get("content", "")).strip() for item in body]
    text = "\n".join(line for line in lines if line)
    if len(text) > max_chars:
        return f"{text[:max_chars]}\n...(已截断，原字幕总长 {len(text)} 字)"
    return text


def _external_credential() -> dict[str, Any]:
    """Optionally load refreshed Bilibili credentials from BILI_CREDENTIAL_FILE."""
    cred_file = os.getenv("BILI_CREDENTIAL_FILE", "").strip()
    if not cred_file:
        return {}
    try:
        with open(os.path.expanduser(cred_file), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def build_credential() -> Any | None:
    """Build a bilibili_api Credential, preferring BILI_CREDENTIAL_FILE over env vars."""
    ext = _external_credential()
    sessdata = str(ext.get("sessdata") or os.getenv("BILI_SESSDATA", "")).strip()
    bili_jct = str(ext.get("bili_jct") or os.getenv("BILI_BILI_JCT", "")).strip()
    buvid3 = str(ext.get("buvid3") or os.getenv("BILI_BUVID3", "")).strip()
    dedeuserid = str(ext.get("dedeuserid") or os.getenv("BILI_DEDEUSERID", "")).strip()
    if not any([sessdata, bili_jct, buvid3]):
        return None

    from bilibili_api import Credential

    return Credential(
        sessdata=sessdata or None,
        bili_jct=bili_jct or None,
        buvid3=buvid3 or None,
        dedeuserid=dedeuserid or None,
    )


def _format_video_item(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize heterogeneous video dictionaries across Bilibili endpoints."""
    stat = item.get("stat") or {}
    owner = item.get("owner") or {}
    return {
        "bvid": item.get("bvid", ""),
        "aid": item.get("aid"),
        "title": strip_html_tags(item.get("title")),
        "description": strip_html_tags(item.get("desc") or item.get("description")),
        "author": item.get("author") or owner.get("name", ""),
        "mid": item.get("mid") or owner.get("mid"),
        "view": stat.get("view", item.get("play")),
        "like": stat.get("like", item.get("like")),
        "danmaku": stat.get("danmaku", item.get("video_review")),
        "duration": item.get("duration"),
        "url": f"https://www.bilibili.com/video/{item.get('bvid', '')}",
    }


def _extract_subtitle_tracks(subtitle_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Extract subtitle track metadata across bilibili-api response shapes."""
    if not isinstance(subtitle_data, dict):
        return []
    if isinstance(subtitle_data.get("subtitles"), list):
        return subtitle_data["subtitles"]
    nested = subtitle_data.get("subtitle")
    if isinstance(nested, dict) and isinstance(nested.get("subtitles"), list):
        return nested["subtitles"]
    return []


class BiliService:
    """Async Bilibili data facade for workflow automation endpoints."""

    def __init__(self, credential: Any | None = None) -> None:
        self._credential = credential

    def _get_credential(self) -> Any | None:
        return self._credential if self._credential is not None else build_credential()

    async def get_hot_videos(self, pn: int = 1, ps: int = 10) -> dict[str, Any]:
        """Fetch Bilibili site-wide hot videos."""
        from bilibili_api import hot

        data = await hot.get_hot_videos(pn=pn, ps=ps)
        raw_items = data.get("list") or []
        return {
            "page": pn,
            "page_size": ps,
            "count": len(raw_items),
            "items": [_format_video_item(item) for item in raw_items],
        }

    async def search_videos(self, keyword: str, page: int = 1, limit: int = 10) -> dict[str, Any]:
        """Search Bilibili videos by keyword."""
        from bilibili_api import search

        type_enum = getattr(search, "SearchObjectType", None) or getattr(search, "SearchType")
        data = await search.search_by_type(
            keyword=keyword,
            search_type=type_enum.VIDEO,
            page=page,
        )
        raw_items = [
            item
            for item in (data.get("result") or [])
            if str(item.get("bvid") or "").strip()
        ][:limit]
        return {
            "keyword": keyword,
            "page": page,
            "count": len(raw_items),
            "items": [_format_video_item(item) for item in raw_items],
        }

    async def get_video_info(self, bvid: str) -> dict[str, Any]:
        """Fetch metadata and primary cid for a video."""
        from bilibili_api import video

        v = video.Video(bvid=bvid, credential=self._get_credential())
        info = await v.get_info()
        formatted = _format_video_item(info)
        formatted["cid"] = info.get("cid")
        formatted["pubdate"] = info.get("pubdate")
        formatted["tname"] = info.get("tname")
        return formatted

    async def get_video_subtitle(
        self,
        bvid: str,
        cid: int | None = None,
        max_chars: int = 200000,
    ) -> dict[str, Any]:
        """Fetch subtitle tracks and compile transcript text, degrading gracefully if unavailable."""
        from bilibili_api import video

        cred = self._get_credential()
        v = video.Video(bvid=bvid, credential=cred)
        info = await v.get_info()
        title = strip_html_tags(info.get("title"))
        description = strip_html_tags(info.get("desc"))
        resolved_cid = cid or info.get("cid")

        def _fallback(message: str) -> dict[str, Any]:
            return {
                "bvid": bvid,
                "cid": resolved_cid,
                "title": title,
                "description": description,
                "has_subtitle": False,
                "language": None,
                "transcript": "",
                "message": message,
            }

        if not resolved_cid:
            return _fallback("未能获取到视频 cid")

        if cred is None or not getattr(cred, "sessdata", None):
            return _fallback(
                "未在 .env 中配置 BILI_SESSDATA，无法拉取 B 站字幕（已自动回退提供视频简介）"
            )

        try:
            subtitle_data = await v.get_subtitle(cid=resolved_cid)
        except Exception as exc:
            return _fallback(f"字幕接口调用失败（{exc}），已自动回退提供视频简介")

        tracks = _extract_subtitle_tracks(subtitle_data)
        valid_tracks = [t for t in tracks if t.get("subtitle_url")]
        if not valid_tracks:
            return _fallback("该视频暂无可用字幕（可能未开启字幕或未生成 AI 字幕）")

        # Prefer Chinese subtitle track when multiple tracks exist.
        preferred = next(
            (t for t in valid_tracks if str(t.get("lan", "")).startswith("zh")),
            valid_tracks[0],
        )
        sub_url = normalize_subtitle_url(preferred["subtitle_url"])

        import httpx

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(sub_url)
                resp.raise_for_status()
                sub_json = resp.json()
        except Exception as exc:
            return _fallback(f"字幕文件下载失败（{exc}），已自动回退提供视频简介")

        transcript = compile_transcript(sub_json.get("body") or [], max_chars=max_chars)
        return {
            "bvid": bvid,
            "cid": resolved_cid,
            "title": title,
            "description": description,
            "has_subtitle": bool(transcript),
            "language": preferred.get("lan_doc") or preferred.get("lan"),
            "subtitle_url": sub_url,
            "transcript": transcript,
        }

    async def get_user_videos(self, uid: int, pn: int = 1, ps: int = 10) -> dict[str, Any]:
        """Fetch uploaded videos for a Bilibili creator (UP主)."""
        from bilibili_api import user

        u = user.User(uid=uid, credential=self._get_credential())
        params = inspect.signature(u.get_videos).parameters
        if "pn" in params:
            kwargs: dict[str, Any] = {"pn": pn}
            if "ps" in params:
                kwargs["ps"] = ps
            data = await u.get_videos(**kwargs)
        else:
            data = await u.get_videos(page=pn)

        vlist = ((data.get("list") or {}).get("vlist") or [])[:ps]
        return {
            "uid": uid,
            "page": pn,
            "count": len(vlist),
            "items": [_format_video_item(item) for item in vlist],
        }
