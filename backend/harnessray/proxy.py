"""HarnessRay 流式转发引擎。默认透传原始请求体，按需启用主动瘦身。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
import json
import logging
import time
import uuid
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
import httpx
from starlette.concurrency import run_in_threadpool

from harnessray.config import Settings
from harnessray.valve import CompactionValve

logger = logging.getLogger("harnessray.proxy")

# 这些网络底层请求头只属于“当前这一跳连接”，转发给下一站时必须剥离，否则容易报错或乱码
HOP_BY_HOP_REQUEST_HEADERS = frozenset(
    {
        "host",
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-length",
        "accept-encoding",
    }
)

HOP_BY_HOP_RESPONSE_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-length",
        "content-encoding",
    }
)

# 复印机内存上限（10 MB），防止极端超长流式响应把内存撑爆
MAX_SSE_CAPTURE_BYTES = 10 * 1024 * 1024


@dataclass
class TokenUsage:
    """单次请求的字数（Token）与前缀缓存命中读数。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0

    @property
    def cache_hit_rate(self) -> float:
        """缓存命中率（0.0 ~ 1.0）。"""
        total_prompt = self.prompt_tokens or (self.cache_hit_tokens + self.cache_miss_tokens)
        if total_prompt <= 0:
            return 0.0
        return self.cache_hit_tokens / total_prompt

    @classmethod
    def from_usage_dict(cls, usage: dict[str, Any] | None) -> "TokenUsage":
        """兼容 DeepSeek、OpenAI、Anthropic 三种常见账单字段格式。"""
        if not isinstance(usage, dict):
            return cls()

        prompt_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        completion_tokens = int(
            usage.get("completion_tokens") or usage.get("output_tokens") or 0
        )
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))

        # 1. 优先读取 DeepSeek 原生明牌字段
        if "prompt_cache_hit_tokens" in usage:
            cache_hit = int(usage.get("prompt_cache_hit_tokens") or 0)
            cache_miss = int(
                usage.get("prompt_cache_miss_tokens")
                if usage.get("prompt_cache_miss_tokens") is not None
                else max(prompt_tokens - cache_hit, 0)
            )
        # 2. 兼容 OpenAI 的 prompt_tokens_details.cached_tokens
        elif isinstance(usage.get("prompt_tokens_details"), dict):
            cache_hit = int(usage["prompt_tokens_details"].get("cached_tokens") or 0)
            cache_miss = max(prompt_tokens - cache_hit, 0)
        # 3. 兼容 Anthropic 的 cache_read_input_tokens
        elif "cache_read_input_tokens" in usage:
            cache_hit = int(usage.get("cache_read_input_tokens") or 0)
            cache_miss = max(prompt_tokens - cache_hit, 0)
        else:
            cache_hit = 0
            cache_miss = prompt_tokens

        return cls(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cache_hit_tokens=cache_hit,
            cache_miss_tokens=cache_miss,
        )


@dataclass
class CapturedExchange:
    """复印机留底的一整笔“一问一答”记录（Day 3 会直接把它存进 SQLite 账本）。"""

    request_id: str
    method: str
    path: str
    model: str
    is_stream: bool
    status_code: int
    latency_ms: float
    request_body: dict[str, Any] | None = None
    response_text: str = ""
    usage: TokenUsage = field(default_factory=TokenUsage)
    error: str | None = None


def parse_sse_capture(raw_bytes: bytes) -> tuple[str, str, TokenUsage]:
    """从挤牙膏式的 SSE 流式数据包里，拼出完整回复、模型名和最后的缓存账单。"""
    text = raw_bytes.decode("utf-8", errors="replace")
    model = ""
    parts: list[str] = []
    usage = TokenUsage()

    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue

        if not isinstance(event, dict):
            continue

        if event.get("model"):
            model = str(event["model"])

        choices = event.get("choices")
        if isinstance(choices, list) and choices:
            delta = choices[0].get("delta")
            if isinstance(delta, dict):
                content = delta.get("content")
                if isinstance(content, str):
                    parts.append(content)

        if isinstance(event.get("usage"), dict):
            usage = TokenUsage.from_usage_dict(event["usage"])

    return model, "".join(parts), usage


def parse_json_response(raw_bytes: bytes) -> tuple[str, str, TokenUsage]:
    """从普通一次性 JSON 响应里提取模型名、回复正文和缓存账单。"""
    try:
        data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return "", "", TokenUsage()

    if not isinstance(data, dict):
        return "", "", TokenUsage()

    model = str(data.get("model") or "")
    content = ""
    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            content = message["content"]

    usage = TokenUsage.from_usage_dict(data.get("usage"))
    return model, content, usage


def format_meter_line(exchange: CapturedExchange) -> str:
    """把一笔请求格式化成终端里一眼看懂的中文水表读数。"""
    mode_label = "流式" if exchange.is_stream else "普通"
    sec = exchange.latency_ms / 1000.0
    u = exchange.usage
    hit_pct = u.cache_hit_rate * 100.0
    return (
        f"[HarnessRay 水表] #{exchange.request_id} | {exchange.model or 'unknown'} | "
        f"{mode_label} | HTTP {exchange.status_code} | {sec:.2f}s | "
        f"输入 {u.prompt_tokens} (缓存命中 {u.cache_hit_tokens} / 命中率 {hit_pct:.1f}%) | "
        f"输出 {u.completion_tokens}"
    )


class ProxyEngine:
    """透明代理核心：负责连接上游大模型并零延迟转发流式/非流式响应。"""

    def __init__(
        self,
        settings: Settings,
        *,
        valve: CompactionValve | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        on_exchange: Callable[[CapturedExchange], None] | None = None,
    ) -> None:
        self.settings = settings
        self.valve = valve or CompactionValve()
        self.on_exchange = on_exchange
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.upstream_timeout_seconds, connect=15.0),
            transport=transport,
        )
        # Day 2 先在内存里记住最近 20 笔水表记录（方便立刻查看），Day 3 换成 SQLite 永久账本
        self.recent_exchanges: list[CapturedExchange] = []

    async def aclose(self) -> None:
        """优雅关闭底层网络连接池。"""
        await self._client.aclose()

    def _record_exchange(self, exchange: CapturedExchange) -> None:
        self.recent_exchanges.append(exchange)
        if len(self.recent_exchanges) > 20:
            self.recent_exchanges.pop(0)
        logger.info(format_meter_line(exchange))
        if self.on_exchange is not None:
            self.on_exchange(exchange)

    def _build_upstream_url(self, target_path: str, query: str) -> str:
        base = self.settings.upstream_base_url.rstrip("/")
        path = target_path.lstrip("/")
        url = f"{base}/{path}"
        if query:
            url = f"{url}?{query}"
        return url

    def _build_upstream_headers(self, request: Request) -> dict[str, str]:
        headers: dict[str, str] = {}
        has_auth = False

        for key, value in request.headers.items():
            lower = key.lower()
            if lower in HOP_BY_HOP_REQUEST_HEADERS:
                continue
            if lower == "authorization":
                has_auth = True
            headers[key] = value

        # 如果调用方没传密钥，而本地 .env 里配了 DEEPSEEK_API_KEY，则自动补上（绝不打印密钥！）
        local_key = self.settings.resolve_deepseek_api_key()
        if not has_auth and local_key:
            headers["Authorization"] = f"Bearer {local_key}"

        return headers

    @staticmethod
    def _filter_response_headers(headers: httpx.Headers) -> dict[str, str]:
        return {
            key: value
            for key, value in headers.items()
            if key.lower() not in HOP_BY_HOP_RESPONSE_HEADERS
        }

    async def forward(self, request: Request, target_path: str) -> Response:
        """转发请求，按上游实际收到的内容记账，流式回复仍逐块传回。"""
        request_id = uuid.uuid4().hex[:8]
        start_time = time.perf_counter()
        config = self.valve.config
        saved_chars = 0

        raw_body = await request.body()
        parsed_body: dict[str, Any] | None = None
        req_model = ""
        is_stream = False

        if raw_body:
            try:
                maybe_json = json.loads(raw_body.decode("utf-8"))
                if isinstance(maybe_json, dict):
                    parsed_body = maybe_json
                    req_model = str(maybe_json.get("model") or "")
                    is_stream = bool(maybe_json.get("stream", False))
            except (ValueError, RecursionError):
                parsed_body = None

        # 只读时绝不重新编码。启用后也仅在内容确实改变时替换原始字节。
        if config.enabled and parsed_body is not None:
            try:
                compacted, saved = await run_in_threadpool(self.valve.apply, parsed_body, config)
                if compacted is not parsed_body:
                    raw_body = json.dumps(
                        compacted, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                    ).encode("utf-8")
                    parsed_body = compacted
                    saved_chars = saved
            except (ValueError, RecursionError, OSError):
                logger.warning("本轮瘦身失败，按原始字节转发")

        upstream_url = self._build_upstream_url(target_path, request.url.query)
        upstream_headers = self._build_upstream_headers(request)

        try:
            upstream_req = self._client.build_request(
                method=request.method,
                url=upstream_url,
                headers=upstream_headers,
                content=raw_body if raw_body else None,
            )
            upstream_resp = await self._client.send(upstream_req, stream=is_stream)
        except httpx.HTTPError as exc:
            latency_ms = (time.perf_counter() - start_time) * 1000.0
            self._record_exchange(
                CapturedExchange(
                    request_id=request_id,
                    method=request.method,
                    path=f"/{target_path.lstrip('/')}",
                    model=req_model,
                    is_stream=is_stream,
                    status_code=502,
                    latency_ms=latency_ms,
                    request_body=parsed_body,
                    error=str(exc),
                )
            )
            return JSONResponse(
                status_code=502,
                content={
                    "error": {
                        "message": f"HarnessRay 无法连接上游大模型 ({self.settings.upstream_base_url}): {exc}",
                        "type": "upstream_connection_error",
                    }
                },
            )

        response_headers = self._filter_response_headers(upstream_resp.headers)
        response_headers["X-HarnessRay-Request-Id"] = request_id
        if config.enabled:
            response_headers["X-HarnessRay-Saved-Chars"] = str(saved_chars)

        # 分支 1：挤牙膏式流式转发（stream: true 且上游返回 2xx）
        if is_stream and 200 <= upstream_resp.status_code < 300:
            captured = bytearray()

            async def event_stream() -> AsyncIterator[bytes]:
                try:
                    async for chunk in upstream_resp.aiter_bytes():
                        if len(captured) < MAX_SSE_CAPTURE_BYTES:
                            remaining = MAX_SSE_CAPTURE_BYTES - len(captured)
                            captured.extend(chunk[:remaining])
                        # 零缓冲：收到一点立刻吐给 AI 助手，不让用户傻等！
                        yield chunk
                finally:
                    await upstream_resp.aclose()
                    latency_ms = (time.perf_counter() - start_time) * 1000.0
                    resp_model, resp_text, usage = parse_sse_capture(bytes(captured))
                    self._record_exchange(
                        CapturedExchange(
                            request_id=request_id,
                            method=request.method,
                            path=f"/{target_path.lstrip('/')}",
                            model=resp_model or req_model,
                            is_stream=True,
                            status_code=upstream_resp.status_code,
                            latency_ms=latency_ms,
                            request_body=parsed_body,
                            response_text=resp_text,
                            usage=usage,
                        )
                    )

            media_type = upstream_resp.headers.get("content-type", "text/event-stream")
            return StreamingResponse(
                event_stream(),
                status_code=upstream_resp.status_code,
                headers=response_headers,
                media_type=media_type,
            )

        # 分支 2：普通一次性响应，或流式请求遇到了 4xx/5xx 上游错误
        try:
            resp_bytes = await upstream_resp.aread()
        finally:
            await upstream_resp.aclose()

        latency_ms = (time.perf_counter() - start_time) * 1000.0
        resp_model, resp_text, usage = parse_json_response(resp_bytes)
        self._record_exchange(
            CapturedExchange(
                request_id=request_id,
                method=request.method,
                path=f"/{target_path.lstrip('/')}",
                model=resp_model or req_model,
                is_stream=is_stream,
                status_code=upstream_resp.status_code,
                latency_ms=latency_ms,
                request_body=parsed_body,
                response_text=resp_text,
                usage=usage,
            )
        )

        media_type = upstream_resp.headers.get("content-type")
        return Response(
            content=resp_bytes,
            status_code=upstream_resp.status_code,
            headers=response_headers,
            media_type=media_type,
        )
