r"""Day 6 真实 AI Agent 多轮工具调用实战大戏（共 4 轮，全部穿过本地 HarnessRay）：

  第 1 轮（冷启动）：带着 3 个工具定义（read_file / grep_code / run_tests）+ 长手册出发；
  第 2 轮（肥肉暴涨但缓存健康）：队尾健康追加一条 100 行巨型工具报错日志（role=tool），
           观察“缓存依然绿灯命中”，同时右侧“上下文肥肉占比条”亮出巨型 tool 块！
  第 3 轮（隐形 Bug 爆发）：3 个工具一字没改，只是排队顺序洗牌（Tool Order Shuffled），
           观察缓存瞬间击穿，且 X-Ray 自动破案指出 tool_order_shuffled！
  第 4 轮（修复排队顺序）：把工具顺序固定回字母序继续追问，观察缓存满血复活！

运行方式（在 D:\harness-ray\backend 目录下）：
  .\.venv\Scripts\python.exe scripts\demo_agent_workflow.py
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

import httpx

PROXY_URL = "http://127.0.0.1:8787/v1/chat/completions"

AGENT_SYSTEM_PROMPT = (
    """你是 HarnessRay 内部的代码排障智能体（Coding Agent）。
你必须严格遵守以下工作规范：
1. 每次排查问题先阅读工具返回日志，再用简短 2 句中文给出定位结论。
2. 严禁臆造未在工具输出中出现的文件名或报错行号。
3. 保持极度简洁，不要复述大段日志原文，只提炼根因与修复步骤。

以下是项目模块架构索引与编码规范手册（用于模拟真实 Coding Agent 的长静态上下文）：
"""
    + "\n".join(
        f"- 架构规范 {i:02d}：所有网络代理模块必须保持零缓冲流式传输、严格分离热流水表与冷原文档案表、使用参数化查询防止注入，并确保工具定义列表始终按名称字母顺序稳定排列以保护云端前缀 KV 缓存不被静默击穿。"
        for i in range(1, 17)
    )
)

TOOL_GREP = {
    "type": "function",
    "function": {
        "name": "grep_code",
        "description": "在代码库中按关键词检索匹配行，返回文件路径与行号。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "要搜索的关键词或正则表达式"},
                "path": {"type": "string", "description": "搜索目录路径"},
            },
            "required": ["query"],
        },
    },
}

TOOL_READ = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "按指定行号范围读取本地源代码文件内容。",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "目标文件相对路径"},
                "start_line": {"type": "integer", "description": "起始行号"},
                "end_line": {"type": "integer", "description": "结束行号"},
            },
            "required": ["path"],
        },
    },
}

TOOL_TEST = {
    "type": "function",
    "function": {
        "name": "run_tests",
        "description": "运行指定模块的自动化单元测试并返回通过/失败摘要。",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "测试文件或测试函数名"},
            },
            "required": ["target"],
        },
    },
}

# 排序稳定的工具清单（好习惯）vs 被洗牌打乱的工具清单（典型框架隐形 Bug）
SORTED_TOOLS = [TOOL_GREP, TOOL_READ, TOOL_TEST]
SHUFFLED_TOOLS = [TOOL_TEST, TOOL_GREP, TOOL_READ]

# 模拟真实开发中工具一次吐回上百行冗长日志（把“上下文桌面”塞满的典型肥肉！）
GIANT_TOOL_LOG = (
    "=== pytest + grep 诊断日志输出（共扫描 120 条记录） ===\n"
    + "\n".join(
        f"[2026-12-19 18:40:{i % 60:02d}] DEBUG worker-{i % 4} scanned module backend/harnessray/module_{i:03d}.py -> OK (0 warnings, elapsed=12ms)"
        for i in range(1, 56)
    )
    + "\n[2026-12-19 18:41:02] ERROR backend/harnessray/cache_guard.py:88 -> PrefixCacheMissError: tool list order changed between turn 2 and turn 3!\n"
    + "\n".join(
        f"[2026-12-19 18:41:{i % 60:02d}] INFO  collector-{i % 3} flushed trace chunk #{i:03d} to local ring buffer (size=4096B)"
        for i in range(1, 45)
    )
)


def send_turn(
    title: str,
    tools: list[dict[str, Any]],
    messages: list[dict[str, Any]],
) -> str:
    print(f"\n{'=' * 66}")
    print(f"▶ {title}")
    print(f"{'=' * 66}")

    payload = {
        "model": "deepseek-chat",
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": 90,
        "tools": tools,
        "tool_choice": "none",  # 本次演示用模拟好的工具日志，强制让模型直接文字回答
        "messages": messages,
    }

    usage: dict[str, int] = {}
    reply_parts: list[str] = []
    req_id = ""
    print("DeepSeek 回复：", end="", flush=True)

    try:
        with httpx.Client(timeout=60.0, trust_env=False) as client:
            with client.stream("POST", PROXY_URL, json=payload) as resp:
                req_id = resp.headers.get("X-HarnessRay-Request-Id", "")
                if resp.status_code != 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    print(f"\n❌ 请求失败（HTTP {resp.status_code}）：{body}")
                    sys.exit(1)

                for line in resp.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    chunk = json.loads(data_str)
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if text:
                            reply_parts.append(text)
                            print(text, end="", flush=True)
                    if isinstance(chunk.get("usage"), dict):
                        usage = chunk["usage"]
    except httpx.ConnectError:
        print("\n❌ 无法连接本地 HarnessRay (http://127.0.0.1:8787)，请先确认后端已启动！")
        sys.exit(1)

    print()
    prompt_tokens = int(usage.get("prompt_tokens", 0))
    hit = int(usage.get("prompt_cache_hit_tokens", 0))
    miss = int(usage.get("prompt_cache_miss_tokens", max(prompt_tokens - hit, 0)))
    hit_rate = (hit / prompt_tokens * 100.0) if prompt_tokens > 0 else 0.0
    print(
        f"📊 编号 #{req_id} | 输入 {prompt_tokens} Token | "
        f"🟢 缓存命中 {hit} ({hit_rate:.1f}%) | 🔴 未命中 {miss}"
    )
    return "".join(reply_parts)


def main() -> None:
    print("🤖 启动 Day 6 真实 Coding Agent 4 轮实战模拟（打开 http://127.0.0.1:5173 可实时看大屏刷新！）")

    # 第 1 轮：冷启动，带 3 个按字母排序的工具 + 系统手册
    turn1_messages: list[dict[str, Any]] = [
        {"role": "system", "content": AGENT_SYSTEM_PROMPT},
        {"role": "user", "content": "准备开始排障，先回复“已就绪”等待我发日志。"},
    ]
    reply1 = send_turn("第 1 轮：携带 3 个工具定义冷启动建缓存", SORTED_TOOLS, turn1_messages)
    time.sleep(1.5)

    # 第 2 轮：健康追加一条模拟的工具调用 + 100 行巨型报错日志（肥肉暴涨但前排未动！）
    turn2_messages = [
        *turn1_messages,
        {
            "role": "assistant",
            "content": reply1,
            "tool_calls": [
                {
                    "id": "call_grep_001",
                    "type": "function",
                    "function": {
                        "name": "grep_code",
                        "arguments": '{"query": "ERROR", "path": "backend/harnessray"}',
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_grep_001",
            "content": GIANT_TOOL_LOG,
        },
        {
            "role": "user",
            "content": "上面是工具吐回的 100 行日志，请用 1 句话指出里面唯一那条 ERROR 报错位置和原因。",
        },
    ]
    reply2 = send_turn(
        "第 2 轮：队尾健康追加 100 行巨型工具日志（看缓存命中 + 肥肉占比暴涨！）",
        SORTED_TOOLS,
        turn2_messages,
    )
    time.sleep(1.5)

    # 第 3 轮：同样 3 个工具，故意把排队顺序洗牌打乱！（模拟 Agent 框架隐形 Bug）
    turn3_messages = [
        *turn2_messages,
        {"role": "assistant", "content": reply2},
        {
            "role": "user",
            "content": "收到！那如果我把工具定义顺序排乱了，对缓存会有什么后果？1 句话回答。",
        },
    ]
    reply3 = send_turn(
        "第 3 轮：触发隐形 Bug —— 工具清单顺序洗牌（亲眼看 4000+ Token 缓存瞬间击穿！）",
        SHUFFLED_TOOLS,
        turn3_messages,
    )
    time.sleep(1.5)

    # 第 4 轮：修复 Bug —— 恢复固定字母序工具清单，并追加最后一问（缓存满血复活！）
    turn4_messages = [
        *turn3_messages,
        {"role": "assistant", "content": reply3},
        {
            "role": "user",
            "content": "我已经把工具顺序固定回字母排序了！请用 1 句话总结怎么用 HarnessRay 防止这种事故。",
        },
    ]
    send_turn(
        "第 4 轮：修复工具顺序回归正常（观察缓存命中率瞬间满血复活！）",
        SORTED_TOOLS,
        turn4_messages,
    )

    print("\n🎉 4 轮 Coding Agent 实战大戏完成！快切回 http://127.0.0.1:5173 查看新生成的红绿 X 光片与肥肉占比条！")


if __name__ == "__main__":
    main()
