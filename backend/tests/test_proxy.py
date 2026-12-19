"""Day 2 & Day 3 透明代理质检员：用本地假上游 + 临时数据库验证转发与落盘闭环。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from harnessray.config import Settings
from harnessray.main import create_app


def _make_settings(tmp_path: Path, **overrides: object) -> Settings:
    """构造测试专用配置，绝不污染本机真实账本或读取本机 .env。"""
    base: dict[str, object] = {
        "upstream_base_url": "https://mock-deepseek.local",
        "deepseek_api_key": "sk-test-local-fallback",
        "db_path": str(tmp_path / "proxy_test.db"),
        "allow_env_hot_reload": False,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def test_non_streaming_proxy_forwards_verbatim_and_persists_to_sqlite(
    tmp_path: Path,
) -> None:
    seen_auth_headers: list[str] = []
    seen_bodies: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("authorization", ""))
        seen_bodies.append(request.content)
        assert str(request.url) == "https://mock-deepseek.local/v1/chat/completions"
        return httpx.Response(
            status_code=200,
            json={
                "id": "chatcmpl-1",
                "model": "deepseek-flash",
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": "你好，我是 DeepSeek！"}}
                ],
                "usage": {
                    "prompt_tokens": 2000,
                    "completion_tokens": 100,
                    "total_tokens": 2100,
                    "prompt_cache_hit_tokens": 1600,
                    "prompt_cache_miss_tokens": 400,
                },
            },
        )

    app = create_app(_make_settings(tmp_path), transport=httpx.MockTransport(handler))
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": "打个招呼"}],
        "stream": False,
    }

    with TestClient(app) as client:
        resp = client.post("/v1/chat/completions", json=payload)
        assert resp.status_code == 200
        request_id = resp.headers.get("X-HarnessRay-Request-Id")
        assert request_id
        assert resp.json()["choices"][0]["message"]["content"] == "你好，我是 DeepSeek！"
        assert seen_auth_headers == ["Bearer sk-test-local-fallback"]
        assert json.loads(seen_bodies[0].decode("utf-8")) == payload

        # 验证 /api/recent 从 SQLite 返回账单与缓存读数
        recent = client.get("/api/recent").json()
        assert recent["count"] == 1
        item = recent["items"][0]
        assert item["request_id"] == request_id
        assert item["model"] == "deepseek-flash"
        assert item["cache_hit_tokens"] == 1600
        assert item["cache_miss_tokens"] == 400
        assert item["cache_hit_rate"] == 80.0
        assert item["saved_by_cache_usd"] > 0

        # 验证 /api/exchanges/{id} 能取出完整原始请求与回复正文
        detail = client.get(f"/api/exchanges/{request_id}").json()
        assert detail["request_body"] == payload
        assert detail["response_text"] == "你好，我是 DeepSeek！"

        # 验证 /api/summary 聚合准确
        summary = client.get("/api/summary").json()
        assert summary["total_requests"] == 1
        assert summary["overall_cache_hit_rate"] == 80.0


def test_streaming_sse_proxy_preserves_chunks_and_captures_final_usage(
    tmp_path: Path,
) -> None:
    sse_chunks = [
        b'data: {"id":"1","model":"deepseek-flash","choices":[{"delta":{"content":"\xe4\xbd\xa0"}}]}\n\n',
        b'data: {"id":"1","model":"deepseek-flash","choices":[{"delta":{"content":"\xe5\xa5\xbd"}}]}\n\n',
        (
            b'data: {"id":"1","model":"deepseek-flash","choices":[{"delta":{}}],'
            b'"usage":{"prompt_tokens":300,"completion_tokens":2,"total_tokens":302,'
            b'"prompt_cache_hit_tokens":256,"prompt_cache_miss_tokens":44}}\n\n'
        ),
        b"data: [DONE]\n\n",
    ]

    class FakeAsyncStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for chunk in sse_chunks:
                yield chunk

    seen_auth_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("authorization", ""))
        return httpx.Response(
            status_code=200,
            headers={"content-type": "text/event-stream; charset=utf-8"},
            stream=FakeAsyncStream(),
        )

    app = create_app(_make_settings(tmp_path), transport=httpx.MockTransport(handler))
    payload = {
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": "流式测试"}],
        "stream": True,
    }

    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json=payload,
            headers={"Authorization": "Bearer sk-caller-own-key"},
        )
        assert resp.status_code == 200
        assert seen_auth_headers == ["Bearer sk-caller-own-key"]
        assert "data: [DONE]" in resp.text

        recent = client.get("/api/recent").json()
        assert recent["count"] == 1
        item = recent["items"][0]
        assert item["is_stream"] is True
        assert item["response_preview"] == "你好"
        assert item["cache_hit_tokens"] == 256
        assert item["cache_miss_tokens"] == 44


def test_upstream_error_passes_through_cleanly(tmp_path: Path) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=401,
            json={"error": {"message": "Invalid API key"}},
        )

    app = create_app(_make_settings(tmp_path), transport=httpx.MockTransport(handler))
    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={"model": "deepseek-chat", "messages": [], "stream": True},
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["message"] == "Invalid API key"
