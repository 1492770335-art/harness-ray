"""用模拟上游和隔离目录验证瘦身、热切换与原始字节透传。"""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx

from harnessray.config import Settings
from harnessray.main import create_app
from harnessray.valve import CompactionValve, ValveConfig


def _client(tmp_path: Path, seen: list[bytes]) -> TestClient:
    def receive(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json={"choices": []})

    settings = Settings(_env_file=None, db_path=str(tmp_path / "test.sqlite"))
    return TestClient(create_app(settings, transport=httpx.MockTransport(receive)))


def test_config_defaults_partial_updates_and_validation(tmp_path: Path) -> None:
    path = "/api/valve/config"
    with _client(tmp_path, []) as client:
        assert client.get(path).json() == {
            "enabled": False,
            "stabilize_tools": True,
            "offload_large_tool_outputs": True,
            "offload_char_threshold": 2500,
        }
        client.post(path, json={"stabilize_tools": False, "offload_char_threshold": 800})
        config = client.post(path, json={"enabled": True}).json()
        assert config["enabled"] and not config["stabilize_tools"]
        assert config["offload_char_threshold"] == 800
        assert client.get("/health").json()["mode"] == "active-compaction"
        for invalid in ({"enabled": "false"}, {"offload_char_threshold": 0}, {"typo": True}):
            assert client.post(path, json=invalid).status_code == 422
        assert client.get(path).json() == config
    with _client(tmp_path, []) as client:
        assert client.get(path).json()["enabled"] is False


def test_proxy_preserves_bytes_before_and_after_switch(tmp_path: Path) -> None:
    seen: list[bytes] = []
    raw = json.dumps({
        "tools": [{"function": {"name": "z"}}, {"function": {"name": "a"}}],
        "messages": [
            {"role": "tool", "content": "日志" * 1400},
            {"role": "user", "content": "请继续"},
        ],
    }, indent=3, ensure_ascii=True).encode() + b"\r\n"
    with _client(tmp_path, seen) as client:
        client.post("/v1/chat/completions", content=raw)
        assert seen == [raw]
        assert not (tmp_path / "offload").exists()
        client.post("/api/valve/config", json={"enabled": True})
        response = client.post("/chat/completions", content=raw)
        forwarded = json.loads(seen[1])
        assert forwarded["tools"][0]["function"]["name"] == "a"
        placeholder = forwarded["messages"][0]["content"]
        assert "取件码" in placeholder
        assert int(response.headers["X-HarnessRay-Saved-Chars"]) == 2800 - len(placeholder)
        request_id = response.headers["X-HarnessRay-Request-Id"]
        assert client.get(f"/api/exchanges/{request_id}").json()["request_body"] == forwarded
        client.post("/api/valve/config", json={"enabled": False})
        client.post("/v1/chat/completions", content=raw)
        assert seen[2] == raw


def test_stable_sort_preserves_equal_names_and_original(tmp_path: Path) -> None:
    valve = CompactionValve(tmp_path)
    valve.update(ValveConfig(enabled=True, offload_large_tool_outputs=False))
    tools = [
        {"function": {"name": "z", "description": "第一个"}},
        {"name": "a"},
        {"function": {"name": "z", "description": "第二个"}},
    ]
    body = {"tools": tools, "messages": [{"role": "tool", "content": "长" * 3000}, {}]}
    result, saved = valve.apply(body)
    assert result["tools"] == [tools[1], tools[0], tools[2]]
    assert body["tools"][0]["function"]["name"] == "z"
    assert result["messages"] == body["messages"]
    assert saved == 0
    assert valve.apply(result)[0] is result


def test_offload_exact_text_preview_and_stable_code(tmp_path: Path) -> None:
    valve = CompactionValve(tmp_path)
    valve.update(ValveConfig(enabled=True, stabilize_tools=False))
    original = "测试🌟\r\n" * 600
    messages = [
        {"role": "tool", "content": original, "tool_call_id": "call_1"},
        {"role": "tool", "content": "字" * 2500},
        {"role": "assistant", "content": original},
        {"role": "tool", "content": [{"text": original}]},
        {"role": "tool", "content": original},
        {"role": "tool", "content": original},
    ]
    body = {"tools": [{"name": "z"}, {"name": "a"}], "messages": messages}
    result, saved = valve.apply(body)
    log, = tmp_path.glob("*.txt")
    assert log.read_bytes() == original.encode("utf-8")
    preview = result["messages"][0]["content"]
    assert log.stem in preview and preview.endswith(original[:200])
    assert result["messages"][0]["tool_call_id"] == "call_1"
    assert result["messages"][4]["content"] == preview
    assert result["messages"][1:4] == messages[1:4]
    assert result["messages"][-1] == messages[-1]
    assert result["tools"] == body["tools"]
    assert saved == 2 * (len(original) - len(preview))
    assert valve.apply(body) == (result, saved)
    assert valve.apply(result) == (result, 0)


def test_unwritable_destination_keeps_original_bytes(tmp_path: Path) -> None:
    (tmp_path / "offload").write_text("占用目录名", encoding="utf-8")
    seen: list[bytes] = []
    raw = json.dumps({"messages": [{"role": "tool", "content": "字" * 801}, {}]}).encode()
    with _client(tmp_path, seen) as client:
        client.post("/api/valve/config", json={"enabled": True, "offload_char_threshold": 800})
        response = client.post("/v1/chat/completions", content=raw)
        assert response.headers["X-HarnessRay-Saved-Chars"] == "0"
        assert seen == [raw]


def test_active_stream_preserves_events_and_ignores_non_json(tmp_path: Path) -> None:
    seen: list[bytes] = []
    events = [b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n', b"data: [DONE]\n\n"]

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for event in events:
                yield event

    def receive(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream())

    settings = Settings(_env_file=None, db_path=str(tmp_path / "stream.sqlite"))
    app = create_app(settings, transport=httpx.MockTransport(receive))
    with TestClient(app) as client:
        client.post("/api/valve/config", json={"enabled": True})
        response = client.post("/v1/chat/completions", json={
            "stream": True,
            "messages": [{"role": "tool", "content": "字" * 2501}, {"role": "user", "content": "继续"}],
        })
        assert response.content == b"".join(events)
        assert int(response.headers["X-HarnessRay-Saved-Chars"]) > 0
        assert "取件码" in json.loads(seen[0])["messages"][0]["content"]
        raw = b"\xff\x00\x10"
        client.post("/v1/files", content=raw)
        assert seen[1] == raw
