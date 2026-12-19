"""HarnessRay 本地永久账本（基于 Python 内置 SQLite）。

生产级数据库设计要点（专门防新手最容易踩的 5 个坑）：
1. WAL 模式 + busy_timeout：前端看账本、后端写流水同时进行也不打架（防 database is locked）。
2. 冷热分表：轻量流水放 exchanges（翻列表毫秒级），厚重聊天原文放 exchange_payloads（点开详情才查）。
3. 版本号迁移表（schema_migrations）：以后加新字段时平滑升级，绝不删旧账本。
4. 全部使用 ? 参数化查询：彻底杜绝 SQL 注入，聊天正文里带任何特殊符号都不会弄坏数据库。
5. 外键约束 + 自动建目录：确保数据完整、开箱即用，且绝不把 API 密钥写进数据库。
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from harnessray.config import REPO_ROOT
from harnessray.pricing import CostBreakdown
from harnessray.proxy import CapturedExchange

CURRENT_SCHEMA_VERSION = 1

MIGRATION_V1_SQL = """
-- 账本版本号登记表：记录数据库已经升级到第几版
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT NOT NULL
);

-- 主表（轻流水）：只放体量小的数字、时间、金额，查询列表和画折线图飞快
CREATE TABLE IF NOT EXISTS exchanges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    model TEXT NOT NULL,
    pricing_model TEXT NOT NULL,
    is_stream INTEGER NOT NULL,
    is_off_peak INTEGER NOT NULL,
    status_code INTEGER NOT NULL,
    latency_ms REAL NOT NULL,
    prompt_tokens INTEGER NOT NULL,
    completion_tokens INTEGER NOT NULL,
    total_tokens INTEGER NOT NULL,
    cache_hit_tokens INTEGER NOT NULL,
    cache_miss_tokens INTEGER NOT NULL,
    cache_hit_rate REAL NOT NULL,
    actual_cost_usd REAL NOT NULL,
    uncached_cost_usd REAL NOT NULL,
    saved_by_cache_usd REAL NOT NULL,
    potential_waste_usd REAL NOT NULL,
    response_preview TEXT NOT NULL,
    error TEXT
);

-- 给主表建一本“按时间倒序的快捷目录”（索引），查最近 50 笔记录不用从头翻整本书
CREATE INDEX IF NOT EXISTS idx_exchanges_created_at ON exchanges (created_at DESC);

-- 副表（重档案）：专门存动辄几万字的完整请求 JSON 和回复正文（留给 Day 4 做逐字断口比对）
CREATE TABLE IF NOT EXISTS exchange_payloads (
    request_id TEXT PRIMARY KEY,
    request_body_json TEXT,
    response_text TEXT NOT NULL,
    FOREIGN KEY (request_id) REFERENCES exchanges (request_id) ON DELETE CASCADE
);
"""


def resolve_db_path(raw_path: str) -> Path:
    """将配置中的相对路径（如 data/harnessray.db）统一解析到项目根目录下。"""
    p = Path(raw_path)
    if p.is_absolute():
        return p
    return REPO_ROOT / p


class SQLiteStore:
    """HarnessRay 的 SQLite 永久账本管理器。"""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_database()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """每次操作打开安全连接：开启外键、WAL 并发读写和 5 秒礼貌等待。"""
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_database(self) -> None:
        """初始化数据库：启用 WAL 并发日志并按版本号建表。"""
        with self._connect() as conn:
            # WAL（预写日志）模式让读和写互不阻塞，是 SQLite 生产环境的标配
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.executescript(MIGRATION_V1_SQL)

            row = conn.execute(
                "SELECT MAX(version) AS v FROM schema_migrations"
            ).fetchone()
            current_v = int(row["v"]) if row and row["v"] is not None else 0
            if current_v < CURRENT_SCHEMA_VERSION:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO schema_migrations (version, applied_at, description)
                    VALUES (?, ?, ?)
                    """,
                    (
                        CURRENT_SCHEMA_VERSION,
                        datetime.now(timezone.utc).isoformat(),
                        "Initial exchanges & exchange_payloads schema with WAL mode",
                    ),
                )

    def get_schema_version(self) -> int:
        """查看当前账本版本号。"""
        with self._connect() as conn:
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            return int(row["v"]) if row and row["v"] is not None else 0

    def get_journal_mode(self) -> str:
        """查看当前日志模式（正常应为 wal）。"""
        with self._connect() as conn:
            row = conn.execute("PRAGMA journal_mode;").fetchone()
            return str(row[0]).lower() if row else ""

    def save_exchange(self, exchange: CapturedExchange, cost: CostBreakdown) -> None:
        """原子写入一笔完整记录：要么主表+原文档案同时记好，要么一起回滚（防半截脏数据）。"""
        created_at = datetime.now(timezone.utc).isoformat()
        usage = exchange.usage
        request_body_json = (
            json.dumps(exchange.request_body, ensure_ascii=False)
            if exchange.request_body is not None
            else None
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO exchanges (
                    request_id, created_at, method, path, model, pricing_model,
                    is_stream, is_off_peak, status_code, latency_ms,
                    prompt_tokens, completion_tokens, total_tokens,
                    cache_hit_tokens, cache_miss_tokens, cache_hit_rate,
                    actual_cost_usd, uncached_cost_usd, saved_by_cache_usd,
                    potential_waste_usd, response_preview, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    exchange.request_id,
                    created_at,
                    exchange.method,
                    exchange.path,
                    exchange.model,
                    cost.pricing_model,
                    int(exchange.is_stream),
                    int(cost.is_off_peak),
                    exchange.status_code,
                    round(exchange.latency_ms, 1),
                    usage.prompt_tokens,
                    usage.completion_tokens,
                    usage.total_tokens,
                    usage.cache_hit_tokens,
                    usage.cache_miss_tokens,
                    round(usage.cache_hit_rate * 100.0, 1),
                    cost.actual_cost_usd,
                    cost.uncached_cost_usd,
                    cost.saved_by_cache_usd,
                    cost.potential_waste_usd,
                    exchange.response_text[:120],
                    exchange.error,
                ),
            )
            conn.execute(
                """
                INSERT INTO exchange_payloads (
                    request_id, request_body_json, response_text
                ) VALUES (?, ?, ?)
                """,
                (
                    exchange.request_id,
                    request_body_json,
                    exchange.response_text,
                ),
            )

    def list_exchanges(self, limit: int = 50) -> list[dict[str, Any]]:
        """快速查询最近 N 笔流水（只翻轻主表，绝不加载厚重聊天原文）。"""
        safe_limit = max(1, min(int(limit), 200))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    request_id, created_at, method, path, model, pricing_model,
                    is_stream, is_off_peak, status_code, latency_ms,
                    prompt_tokens, completion_tokens, total_tokens,
                    cache_hit_tokens, cache_miss_tokens, cache_hit_rate,
                    actual_cost_usd, uncached_cost_usd, saved_by_cache_usd,
                    potential_waste_usd, response_preview, error
                FROM exchanges
                ORDER BY id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [self._row_to_summary_dict(row) for row in rows]

    def get_exchange_detail(self, request_id: str) -> dict[str, Any] | None:
        """按身份证号取出单笔请求的全部详情（含完整请求 JSON 与完整回复正文）。"""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    e.*,
                    p.request_body_json,
                    p.response_text
                FROM exchanges e
                LEFT JOIN exchange_payloads p ON e.request_id = p.request_id
                WHERE e.request_id = ?
                """,
                (request_id,),
            ).fetchone()

        if row is None:
            return None

        detail = self._row_to_summary_dict(row)
        raw_req = row["request_body_json"]
        detail["request_body"] = json.loads(raw_req) if raw_req else None
        detail["response_text"] = row["response_text"] or ""
        return detail

    def get_previous_exchange_detail(self, request_id: str) -> dict[str, Any] | None:
        """找到指定请求紧挨着的“上一笔成功对话记录”（用于 Day 4 前缀断口比对）。"""
        with self._connect() as conn:
            curr = conn.execute(
                "SELECT id, path FROM exchanges WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if curr is None:
                return None

            prev_row = conn.execute(
                """
                SELECT
                    e.*,
                    p.request_body_json,
                    p.response_text
                FROM exchanges e
                LEFT JOIN exchange_payloads p ON e.request_id = p.request_id
                WHERE e.id < ?
                  AND e.path = ?
                  AND e.status_code >= 200 AND e.status_code < 300
                ORDER BY e.id DESC
                LIMIT 1
                """,
                (int(curr["id"]), str(curr["path"])),
            ).fetchone()

        if prev_row is None:
            return None

        detail = self._row_to_summary_dict(prev_row)
        raw_req = prev_row["request_body_json"]
        detail["request_body"] = json.loads(raw_req) if raw_req else None
        detail["response_text"] = prev_row["response_text"] or ""
        return detail

    def get_latest_exchange_id(self) -> str | None:
        """获取账本里最新一笔成功请求的身份证号。"""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT request_id FROM exchanges
                WHERE status_code >= 200 AND status_code < 300
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()
        return str(row["request_id"]) if row else None

    def get_summary_stats(self) -> dict[str, Any]:
        """汇总整本账本的总请求数、总体缓存命中率、累计花销与累计省钱额。"""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_requests,
                    COALESCE(SUM(prompt_tokens), 0) AS total_prompt_tokens,
                    COALESCE(SUM(completion_tokens), 0) AS total_completion_tokens,
                    COALESCE(SUM(cache_hit_tokens), 0) AS total_cache_hit_tokens,
                    COALESCE(SUM(cache_miss_tokens), 0) AS total_cache_miss_tokens,
                    COALESCE(SUM(actual_cost_usd), 0.0) AS total_actual_cost_usd,
                    COALESCE(SUM(uncached_cost_usd), 0.0) AS total_uncached_cost_usd,
                    COALESCE(SUM(saved_by_cache_usd), 0.0) AS total_saved_by_cache_usd,
                    COALESCE(SUM(potential_waste_usd), 0.0) AS total_potential_waste_usd
                FROM exchanges
                """
            ).fetchone()

        total_prompt = int(row["total_prompt_tokens"])
        total_hit = int(row["total_cache_hit_tokens"])
        overall_hit_rate = round((total_hit / total_prompt * 100.0), 1) if total_prompt > 0 else 0.0

        return {
            "total_requests": int(row["total_requests"]),
            "total_prompt_tokens": total_prompt,
            "total_completion_tokens": int(row["total_completion_tokens"]),
            "total_cache_hit_tokens": total_hit,
            "total_cache_miss_tokens": int(row["total_cache_miss_tokens"]),
            "overall_cache_hit_rate": overall_hit_rate,
            "total_actual_cost_usd": round(float(row["total_actual_cost_usd"]), 6),
            "total_uncached_cost_usd": round(float(row["total_uncached_cost_usd"]), 6),
            "total_saved_by_cache_usd": round(float(row["total_saved_by_cache_usd"]), 6),
            "total_potential_waste_usd": round(float(row["total_potential_waste_usd"]), 6),
        }

    @staticmethod
    def _row_to_summary_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "request_id": row["request_id"],
            "created_at": row["created_at"],
            "method": row["method"],
            "path": row["path"],
            "model": row["model"],
            "pricing_model": row["pricing_model"],
            "is_stream": bool(row["is_stream"]),
            "is_off_peak": bool(row["is_off_peak"]),
            "status_code": int(row["status_code"]),
            "latency_ms": float(row["latency_ms"]),
            "prompt_tokens": int(row["prompt_tokens"]),
            "completion_tokens": int(row["completion_tokens"]),
            "total_tokens": int(row["total_tokens"]),
            "cache_hit_tokens": int(row["cache_hit_tokens"]),
            "cache_miss_tokens": int(row["cache_miss_tokens"]),
            "cache_hit_rate": float(row["cache_hit_rate"]),
            "actual_cost_usd": float(row["actual_cost_usd"]),
            "uncached_cost_usd": float(row["uncached_cost_usd"]),
            "saved_by_cache_usd": float(row["saved_by_cache_usd"]),
            "potential_waste_usd": float(row["potential_waste_usd"]),
            "response_preview": row["response_preview"],
            "error": row["error"],
        }
