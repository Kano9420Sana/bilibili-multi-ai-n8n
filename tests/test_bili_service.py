"""Offline unit tests for Bilibili workflow bridge helpers and service."""

from __future__ import annotations

import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from app.bili_service import (
    BiliService,
    _extract_subtitle_tracks,
    compile_transcript,
    normalize_subtitle_url,
    strip_html_tags,
)


class HelperTests(unittest.TestCase):
    """Tests for pure parsing and formatting helpers."""

    def test_strip_html_tags(self) -> None:
        raw = '<em class="keyword">Gemini</em> 接入 B站教程'
        self.assertEqual(strip_html_tags(raw), "Gemini 接入 B站教程")
        self.assertEqual(strip_html_tags(None), "")

    def test_normalize_subtitle_url(self) -> None:
        self.assertEqual(
            normalize_subtitle_url("//aisubtitle.hdslb.com/bfs/subtitle/test.json"),
            "https://aisubtitle.hdslb.com/bfs/subtitle/test.json",
        )
        self.assertEqual(
            normalize_subtitle_url("https://example.com/a.json"),
            "https://example.com/a.json",
        )

    def test_compile_transcript_and_truncation(self) -> None:
        body = [{"content": "第一句"}, {"content": "  "}, {"content": "第二句"}]
        self.assertEqual(compile_transcript(body), "第一句\n第二句")

        long_body = [{"content": "a" * 50}]
        truncated = compile_transcript(long_body, max_chars=20)
        self.assertTrue(truncated.startswith("a" * 20))
        self.assertIn("已截断", truncated)

    def test_extract_subtitle_tracks_handles_none(self) -> None:
        self.assertEqual(_extract_subtitle_tracks(None), [])
        self.assertEqual(_extract_subtitle_tracks({}), [])


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    """Tests for BiliService methods with mocked bilibili_api and httpx."""

    async def test_get_hot_videos(self) -> None:
        fake_hot = types.SimpleNamespace(
            get_hot_videos=AsyncMock(
                return_value={
                    "list": [
                        {
                            "bvid": "BV1test123",
                            "aid": 1001,
                            "title": "测试热门视频",
                            "desc": "简介",
                            "owner": {"name": "测试UP", "mid": 42},
                            "stat": {"view": 12345, "like": 500, "danmaku": 80},
                            "duration": 180,
                        }
                    ]
                }
            )
        )
        fake_pkg = types.SimpleNamespace(hot=fake_hot)

        with patch.dict(sys.modules, {"bilibili_api": fake_pkg}):
            service = BiliService()
            res = await service.get_hot_videos(pn=1, ps=5)

        self.assertEqual(res["count"], 1)
        self.assertEqual(res["items"][0]["bvid"], "BV1test123")
        self.assertEqual(res["items"][0]["author"], "测试UP")
        self.assertEqual(res["items"][0]["view"], 12345)

    async def test_get_video_subtitle(self) -> None:
        fake_video_instance = MagicMock()
        fake_video_instance.get_info = AsyncMock(
            return_value={"title": "字幕测试视频", "cid": 998877}
        )
        fake_video_instance.get_subtitle = AsyncMock(
            return_value={
                "subtitles": [
                    {
                        "lan": "zh-CN",
                        "lan_doc": "中文（中国）",
                        "subtitle_url": "//aisubtitle.hdslb.com/bfs/subtitle/demo.json",
                    }
                ]
            }
        )
        fake_video_mod = types.SimpleNamespace(Video=MagicMock(return_value=fake_video_instance))
        fake_pkg = types.SimpleNamespace(video=fake_video_mod)

        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json = MagicMock(
            return_value={"body": [{"content": "大家好"}, {"content": "欢迎来到工作流教程"}]}
        )
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get = AsyncMock(return_value=mock_resp)

        fake_httpx = types.SimpleNamespace(AsyncClient=MagicMock(return_value=mock_client))

        with patch.dict(sys.modules, {"bilibili_api": fake_pkg, "httpx": fake_httpx}):
            service = BiliService(credential=types.SimpleNamespace(sessdata="fake-sessdata"))
            res = await service.get_video_subtitle(bvid="BV1sub123")

        self.assertTrue(res["has_subtitle"])
        self.assertEqual(res["cid"], 998877)
        self.assertEqual(res["transcript"], "大家好\n欢迎来到工作流教程")
        self.assertEqual(res["subtitle_url"], "https://aisubtitle.hdslb.com/bfs/subtitle/demo.json")

    async def test_get_video_subtitle_without_sessdata_falls_back(self) -> None:
        fake_video_instance = MagicMock()
        fake_video_instance.get_info = AsyncMock(
            return_value={"title": "无Cookie测试", "desc": "这是视频简介", "cid": 12345}
        )
        fake_video_mod = types.SimpleNamespace(Video=MagicMock(return_value=fake_video_instance))
        fake_pkg = types.SimpleNamespace(video=fake_video_mod)

        with (
            patch.dict(sys.modules, {"bilibili_api": fake_pkg}),
            patch.dict("os.environ", {"BILI_SESSDATA": "", "BILI_BILI_JCT": "", "BILI_BUVID3": ""}),
        ):
            service = BiliService()
            res = await service.get_video_subtitle(bvid="BV1nosess")

        self.assertFalse(res["has_subtitle"])
        self.assertEqual(res["description"], "这是视频简介")
        self.assertIn("BILI_SESSDATA", res["message"])

    async def test_get_video_subtitle_upstream_error_falls_back(self) -> None:
        fake_video_instance = MagicMock()
        fake_video_instance.get_info = AsyncMock(
            return_value={"title": "报错回退测试", "desc": "视频简介内容", "cid": 54321}
        )
        fake_video_instance.get_subtitle = AsyncMock(side_effect=RuntimeError("mock error"))
        fake_video_mod = types.SimpleNamespace(Video=MagicMock(return_value=fake_video_instance))
        fake_pkg = types.SimpleNamespace(video=fake_video_mod)

        with patch.dict(sys.modules, {"bilibili_api": fake_pkg}):
            service = BiliService(credential=types.SimpleNamespace(sessdata="fake-sessdata"))
            res = await service.get_video_subtitle(bvid="BV1err")

        self.assertFalse(res["has_subtitle"])
        self.assertEqual(res["description"], "视频简介内容")
        self.assertIn("mock error", res["message"])

    async def test_build_credential_prefers_external_file(self) -> None:
        import tempfile

        from app.bili_service import build_credential

        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
            json.dump({"sessdata": "file-sess", "bili_jct": "file-jct", "buvid3": "file-buvid"}, tf)
            cred_path = tf.name

        fake_cred_cls = MagicMock(side_effect=lambda **kw: types.SimpleNamespace(**kw))
        fake_pkg = types.SimpleNamespace(Credential=fake_cred_cls)

        try:
            with (
                patch.dict(sys.modules, {"bilibili_api": fake_pkg}),
                patch.dict("os.environ", {"BILI_CREDENTIAL_FILE": cred_path, "BILI_SESSDATA": "env-sess"}),
            ):
                cred = build_credential()
        finally:
            Path(cred_path).unlink(missing_ok=True)

        self.assertIsNotNone(cred)
        self.assertEqual(cred.sessdata, "file-sess")
        self.assertEqual(cred.bili_jct, "file-jct")

    async def test_search_videos_filters_empty_bvid(self) -> None:
        fake_search = types.SimpleNamespace(
            SearchObjectType=types.SimpleNamespace(VIDEO="video"),
            search_by_type=AsyncMock(
                return_value={
                    "result": [
                        {"bvid": "", "title": "无效卡片"},
                        {"bvid": "BV1valid1", "title": "有效视频1", "author": "UP1", "play": 100},
                        {"bvid": "BV1valid2", "title": "有效视频2", "author": "UP2", "play": 200},
                    ]
                }
            ),
        )
        fake_pkg = types.SimpleNamespace(search=fake_search)

        with patch.dict(sys.modules, {"bilibili_api": fake_pkg}):
            service = BiliService()
            res = await service.search_videos(keyword="MCP", limit=2)

        self.assertEqual(res["count"], 2)
        self.assertEqual([x["bvid"] for x in res["items"]], ["BV1valid1", "BV1valid2"])


class WorkflowJsonTests(unittest.TestCase):
    """Ensure the exported n8n workflow files are valid JSON with expected nodes."""

    def test_n8n_workflow_valid(self) -> None:
        workflow_path = Path(__file__).resolve().parents[1] / "n8n" / "bilibili-gemini-daily-digest.json"
        data = json.loads(workflow_path.read_text(encoding="utf-8"))
        node_names = {node["name"] for node in data["nodes"]}
        self.assertIn("Config", node_names)
        self.assertIn("Fetch Bilibili Hot Videos", node_names)
        self.assertIn("Call Gemini Interactions API", node_names)
        self.assertIn("Extract Digest Text", node_names)

    def test_n8n_multi_ai_workflow_valid(self) -> None:
        workflow_path = Path(__file__).resolve().parents[1] / "n8n" / "bilibili-multi-ai-daily-digest.json"
        raw_text = workflow_path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
        nodes = {node["name"]: node for node in data["nodes"]}

        expected_nodes = {
            "Webhook",
            "Manual Trigger",
            "Config",
            "Fetch Bilibili Search Videos",
            "Split Out",
            "Limit",
            "Fetch Video Subtitles",
            "Build AI Prompt",
            "Switch AI Provider",
            "Call Gemini Interactions API",
            "Call OpenAI Compatible API",
            "Call Anthropic Claude API",
            "Extract Digest Text",
            "Respond to Webhook",
            "Send a message",
        }
        self.assertEqual(set(nodes.keys()), expected_nodes)

        # Webhook should explicitly be GET and wait for Respond to Webhook node
        self.assertEqual(nodes["Webhook"]["parameters"].get("httpMethod"), "GET")
        self.assertEqual(nodes["Webhook"]["parameters"].get("responseMode"), "responseNode")

        # Subtitle fetch should continue on error and batch sequentially
        self.assertEqual(nodes["Fetch Video Subtitles"].get("onError"), "continueRegularOutput")
        self.assertIn("batching", nodes["Fetch Video Subtitles"]["parameters"]["options"])

        # Config should expose all provider base URLs & placeholder keys
        cfg_fields = {
            item["name"]: item["value"]
            for item in nodes["Config"]["parameters"]["assignments"]["assignments"]
        }
        self.assertIn("claude_base_url", cfg_fields)
        self.assertIn("openai_base_url", cfg_fields)
        self.assertIn("ai_provider", cfg_fields)
        self.assertIn("keyword", cfg_fields)
        self.assertEqual(cfg_fields["bili_api_key"], "YOUR_BRIDGE_API_KEY")

        # Gmail should be plain text without credentials embedded
        self.assertEqual(nodes["Send a message"]["parameters"].get("emailType"), "text")
        self.assertNotIn("credentials", nodes["Send a message"])

        # All connection targets must exist
        for src, conn in data["connections"].items():
            self.assertIn(src, nodes)
            for branch in conn.get("main", []):
                for edge in branch:
                    self.assertIn(edge["node"], nodes)


if __name__ == "__main__":
    unittest.main()
