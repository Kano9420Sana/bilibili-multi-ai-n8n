"""FastAPI HTTP bridge exposing Bilibili capabilities for n8n/Dify workflows."""

from __future__ import annotations

import os
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query

from app.bili_service import BiliService

load_dotenv()

app = FastAPI(
    title="Bilibili Workflow Bridge",
    description="为 n8n / Dify / Gemini 工作流提供 B 站热门、搜索、字幕与 UP 主投稿查询接口。",
    version="0.1.0",
)

bili_service = BiliService()


def verify_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """Validate optional BRIDGE_API_KEY via X-API-Key or Bearer token."""
    expected = os.getenv("BRIDGE_API_KEY", "").strip()
    if not expected:
        return

    bearer = ""
    if authorization and authorization.lower().startswith("bearer "):
        bearer = authorization[7:].strip()

    if x_api_key != expected and bearer != expected:
        raise HTTPException(status_code=401, detail="Invalid API key")


async def _run_or_502(coro: Any) -> dict[str, Any]:
    """Execute upstream Bilibili call and wrap failures as HTTP 502."""
    try:
        return await coro
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Bilibili upstream error: {exc}") from exc


@app.get("/health")
async def health() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok"}


@app.get("/bilibili/hot", dependencies=[Depends(verify_api_key)])
async def get_hot(
    pn: int = Query(default=1, ge=1, description="页码"),
    ps: int = Query(default=10, ge=1, le=50, description="每页数量"),
) -> dict[str, Any]:
    """Get Bilibili trending/hot videos."""
    return await _run_or_502(bili_service.get_hot_videos(pn=pn, ps=ps))


@app.get("/bilibili/search", dependencies=[Depends(verify_api_key)])
async def search_videos(
    keyword: str = Query(..., min_length=1, description="搜索关键词"),
    page: int = Query(default=1, ge=1, description="页码"),
    limit: int = Query(default=10, ge=1, le=30, description="返回数量上限"),
) -> dict[str, Any]:
    """Search Bilibili videos by keyword."""
    return await _run_or_502(bili_service.search_videos(keyword=keyword, page=page, limit=limit))


@app.get("/bilibili/video/{bvid}", dependencies=[Depends(verify_api_key)])
async def get_video(bvid: str) -> dict[str, Any]:
    """Get metadata for a single Bilibili video."""
    return await _run_or_502(bili_service.get_video_info(bvid=bvid))


@app.get("/bilibili/subtitle/{bvid}", dependencies=[Depends(verify_api_key)])
async def get_subtitle(
    bvid: str,
    cid: int | None = Query(default=None, description="可选分P cid，不传则自动取首P"),
    max_chars: int = Query(default=200000, ge=500, le=1000000, description="字幕文本最大字数（默认不再截断，交给 Gemini 吃全文）"),
) -> dict[str, Any]:
    """Get compiled transcript text for a Bilibili video."""
    return await _run_or_502(
        bili_service.get_video_subtitle(bvid=bvid, cid=cid, max_chars=max_chars)
    )


@app.get("/bilibili/user/{uid}/videos", dependencies=[Depends(verify_api_key)])
async def get_user_videos(
    uid: int,
    pn: int = Query(default=1, ge=1, description="页码"),
    ps: int = Query(default=10, ge=1, le=30, description="返回数量上限"),
) -> dict[str, Any]:
    """Get uploaded videos for a Bilibili creator."""
    return await _run_or_502(bili_service.get_user_videos(uid=uid, pn=pn, ps=ps))
