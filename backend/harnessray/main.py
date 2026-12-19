"""HarnessRay 主入口：整合门卫室状态页、透明流式代理与 SQLite 永久账本。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from html import escape
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
import httpx

from harnessray import __version__
from harnessray.config import Settings, settings as default_settings
from harnessray.pricing import calculate_cost
from harnessray.proxy import CapturedExchange, ProxyEngine
from harnessray.storage import SQLiteStore, resolve_db_path
from harnessray.valve import CompactionValve, ValveConfig
from harnessray.xray import diagnose_prefix_diff

# 让终端清晰打印每一笔水表读数
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("harnessray.app")


def create_app(
    custom_settings: Settings | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """工厂函数：组装 HarnessRay 应用（方便生产运行，也方便测试注入模拟上游和临时账本）。"""
    app_settings = custom_settings or default_settings
    store = SQLiteStore(resolve_db_path(app_settings.db_path))
    valve = CompactionValve(store.db_path.parent / "offload")

    def persist_exchange(exchange: CapturedExchange) -> None:
        """容错隔离：即使记账偶发异常，也绝不弄崩正常聊天转发。"""
        try:
            cost = calculate_cost(exchange.model, exchange.usage)
            store.save_exchange(exchange, cost)
        except Exception:
            logger.exception("写入本地 SQLite 账本失败（不影响主链路转发）")

    proxy_engine = ProxyEngine(
        app_settings,
        valve=valve,
        transport=transport,
        on_exchange=persist_exchange,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await proxy_engine.aclose()

    app = FastAPI(
        title="HarnessRay",
        description="Agent Harness X-Ray & Active Context Compaction Proxy",
        version=__version__,
        lifespan=lifespan,
    )
    # 为 Day 5 本地 React 监控大屏（默认 5173 端口）提前放行跨域读取
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )
    app.state.settings = app_settings
    app.state.store = store
    app.state.proxy_engine = proxy_engine
    app.state.valve = valve

    @app.get("/api/valve/config")
    async def get_valve_config() -> ValveConfig:
        """读取本进程的实时瘦身策略。"""
        return valve.config

    @app.post("/api/valve/config")
    async def update_valve_config(patch: ValveConfig) -> ValveConfig:
        """仅修改提交的选项，从下一笔请求起生效。"""
        return valve.update(patch)

    @app.get("/health")
    def health_check() -> dict[str, Any]:
        """机器可读的体检心跳接口。"""
        summary = store.get_summary_stats()
        enabled = valve.config.enabled
        return {
            "status": "ok",
            "service": "HarnessRay",
            "version": __version__,
            "mode": "active-compaction" if enabled else app_settings.mode,
            "upstream_base_url": app_settings.upstream_base_url,
            "has_local_api_key": bool(app_settings.resolve_deepseek_api_key()),
            "db_path": str(store.db_path),
            "db_schema_version": store.get_schema_version(),
            "db_journal_mode": store.get_journal_mode(),
            "total_recorded_requests": summary["total_requests"],
            "message": f"门卫室已上岗（{'主动瘦身阀已开启' if enabled else '只看不改'} · 永久账本已开启）",
        }

    @app.get("/api/recent")
    def recent_meter_readings(
        limit: int = Query(default=50, ge=1, le=200),
    ) -> dict[str, Any]:
        """从 SQLite 永久账本查询最近 N 笔水表与账单读数（重启不丢失）。"""
        items = store.list_exchanges(limit=limit)
        return {"count": len(items), "items": items}

    @app.get("/api/summary")
    def ledger_summary() -> dict[str, Any]:
        """汇总累计请求数、总体缓存命中率、实际花销与靠缓存省下的钱。"""
        stats = store.get_summary_stats()
        stats["db_path"] = str(store.db_path)
        stats["schema_version"] = store.get_schema_version()
        stats["journal_mode"] = store.get_journal_mode()
        return stats

    @app.get("/api/exchanges/{request_id}")
    def exchange_detail(request_id: str) -> dict[str, Any]:
        """按请求编号查看完整详情（含实际转发的请求 JSON 与回复正文）。"""
        detail = store.get_exchange_detail(request_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"未找到编号为 {request_id} 的记录")
        return detail

    @app.get("/api/exchanges/{request_id}/xray")
    def exchange_xray_diagnosis(
        request_id: str,
        compare_to: str | None = Query(
            default=None,
            description="可选：手动指定要对照的另一笔 request_id；留空则自动与上一轮比对",
        ),
    ) -> dict[str, Any]:
        """对指定请求执行 LCP 前缀断口诊断与上下文肥肉体检。"""
        curr = store.get_exchange_detail(request_id)
        if curr is None:
            raise HTTPException(status_code=404, detail=f"未找到编号为 {request_id} 的记录")

        if compare_to:
            prev = store.get_exchange_detail(compare_to)
            if prev is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"未找到对照基准记录 {compare_to}",
                )
        else:
            prev = store.get_previous_exchange_detail(request_id)

        return diagnose_prefix_diff(curr, prev)

    @app.get("/api/xray/latest")
    def latest_xray_diagnosis() -> dict[str, Any]:
        """一键诊断账本中最新一笔对话（自动与紧挨着的上一轮对比）。"""
        latest_id = store.get_latest_exchange_id()
        if latest_id is None:
            return {
                "status": "empty",
                "message": "账本里还没有记录，先发送两轮对话吧！",
            }
        curr = store.get_exchange_detail(latest_id)
        if curr is None:
            raise HTTPException(status_code=404, detail="未找到最新记录详情")
        prev = store.get_previous_exchange_detail(latest_id)
        return diagnose_prefix_diff(curr, prev)

    @app.get("/", response_class=HTMLResponse)
    def home_page() -> str:
        """给人类看的欢迎状态页：展示门卫室状态、账本累计数据与快捷入口。"""
        upstream = escape(app_settings.upstream_base_url)
        listen_addr = escape(f"http://{app_settings.host}:{app_settings.port}")
        proxy_base_url = escape(f"http://{app_settings.host}:{app_settings.port}/v1")
        version = escape(__version__)
        key_status = (
            "已从 .env 读取 ✅"
            if app_settings.resolve_deepseek_api_key()
            else "未在 .env 填写（将透传调用方自带密钥）"
        )
        stats = store.get_summary_stats()
        db_mode = escape(store.get_journal_mode().upper())

        return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>HarnessRay · 永久账本与中转站运行中</title>
  <style>
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      background: #0b1020;
      color: #e6edf7;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif;
    }}
    .card {{
      width: min(640px, 92vw);
      background: #131b31;
      border: 1px solid #263459;
      border-radius: 16px;
      padding: 28px 32px;
      box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 6px 12px;
      border-radius: 999px;
      background: rgba(34, 197, 94, 0.14);
      color: #4ade80;
      font-size: 13px;
      font-weight: 600;
    }}
    .dot {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: #4ade80;
    }}
    h1 {{
      margin: 16px 0 8px;
      font-size: 26px;
    }}
    p {{
      margin: 0 0 20px;
      color: #9fb0d0;
      line-height: 1.6;
    }}
    .kpis {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px;
      margin-bottom: 16px;
    }}
    .kpi {{
      background: #0d1427;
      border: 1px solid #1e2a4a;
      border-radius: 12px;
      padding: 12px 14px;
    }}
    .kpi-label {{
      font-size: 12px;
      color: #7f92b8;
      margin-bottom: 6px;
    }}
    .kpi-value {{
      font-size: 18px;
      font-weight: 700;
      font-family: Consolas, monospace;
      color: #e6edf7;
    }}
    .kpi-value.green {{ color: #4ade80; }}
    .grid {{
      display: grid;
      gap: 10px;
      background: #0d1427;
      border: 1px solid #1e2a4a;
      border-radius: 12px;
      padding: 16px;
      font-size: 14px;
    }}
    .row {{
      display: flex;
      justify-content: space-between;
      gap: 16px;
    }}
    .label {{ color: #7f92b8; }}
    .val {{ color: #e6edf7; font-family: Consolas, monospace; text-align: right; }}
    .links {{
      margin-top: 20px;
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 14px;
      padding: 8px 14px;
      border: 1px solid #284072;
      border-radius: 8px;
    }}
    a:hover {{ background: rgba(96, 165, 250, 0.12); }}
  </style>
</head>
<body>
  <main class="card">
    <div class="badge"><span class="dot"></span>{'主动瘦身阀已开启' if valve.config.enabled else '只看不改'} · 前缀缓存诊断（{db_mode} 账本）</div>
    <h1>HarnessRay 门卫室已上岗</h1>
    <p>所有穿过这里的对话都会自动记入本地永久账本，关机重启也不丢失，并实时核算前缀缓存省钱额与潜在冤枉钱。</p>
    <section class="kpis">
      <div class="kpi">
        <div class="kpi-label">累计记录请求</div>
        <div class="kpi-value">{stats['total_requests']} 笔</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">总体缓存命中率</div>
        <div class="kpi-value green">{stats['overall_cache_hit_rate']:.1f}%</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">累计实花 / 省下 (USD)</div>
        <div class="kpi-value">${stats['total_actual_cost_usd']:.5f}</div>
      </div>
    </section>
    <section class="grid">
      <div class="row"><span class="label">服务版本</span><span class="val">v{version}</span></div>
      <div class="row"><span class="label">本地门牌号</span><span class="val">{listen_addr}</span></div>
      <div class="row"><span class="label">中转接入地址 (BASE_URL)</span><span class="val">{proxy_base_url}</span></div>
      <div class="row"><span class="label">上游大模型</span><span class="val">{upstream}</span></div>
      <div class="row"><span class="label">本地 DeepSeek 密钥</span><span class="val">{key_status}</span></div>
      <div class="row"><span class="label">缓存已省 / 潜在冤枉钱</span><span class="val">省 ${stats['total_saved_by_cache_usd']:.6f} / 潜在多花 ${stats['total_potential_waste_usd']:.6f}</span></div>
    </section>
    <div class="links">
      <a href="/api/xray/latest">🔬 最新断口 X-Ray 诊断 (/api/xray/latest)</a>
      <a href="/api/summary">总账汇总 (/api/summary)</a>
      <a href="/api/recent">最近流水 (/api/recent)</a>
      <a href="/health">心跳体检 (/health)</a>
      <a href="/docs">自动接口文档 (/docs)</a>
    </div>
  </main>
</body>
</html>
"""

    @app.api_route(
        "/v1/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    )
    async def proxy_v1(path: str, request: Request) -> Response:
        """兼容所有 OpenAI / DeepSeek 标准 /v1/* 接口的透明转发入口。"""
        return await proxy_engine.forward(request, f"v1/{path}")

    @app.api_route("/chat/completions", methods=["POST"])
    async def proxy_chat_completions_root(request: Request) -> Response:
        """兼容不带 /v1 前缀直接请求 /chat/completions 的 DeepSeek 客户端。"""
        return await proxy_engine.forward(request, "chat/completions")

    @app.api_route("/models", methods=["GET"])
    async def proxy_models_root(request: Request) -> Response:
        """兼容不带 /v1 前缀直接请求 /models 的客户端。"""
        return await proxy_engine.forward(request, "models")

    return app


app = create_app()
