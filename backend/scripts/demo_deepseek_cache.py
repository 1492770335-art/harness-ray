r"""Day 2 亲眼见证演示脚本：
连发 3 轮真实 DeepSeek 流式请求，全部穿过本地 HarnessRay 门卫室：
  第 1 轮：固定长开头（建立前缀缓存“读书笔记”）
  第 2 轮：一字不差的相同开头（亲眼看缓存命中率飙升！）
  第 3 轮：故意在开头塞一个“当前时间”（亲眼看缓存瞬间被击穿归零！）

运行方式（在 D:\harness-ray\backend 目录下）：
  .\.venv\Scripts\python.exe scripts\demo_deepseek_cache.py
"""

from __future__ import annotations

from datetime import datetime
import json
import sys
import time

import httpx

PROXY_URL = "http://127.0.0.1:8787/v1/chat/completions"

# 构造一份贴近真实 AI Agent 长度的固定“上岗手册”（约 1200+ Token），确保跨越各大模型的前缀缓存起存门槛
STATIC_SYSTEM_PROMPT = (
    """你是一位严谨、温和的软件架构导师，正在辅导一位零基础总设计师从零打造名为 HarnessRay 的开源项目。
你的回答必须遵守以下 6 条核心上岗守则：
1. 始终使用大白话和生活类比解释技术概念，绝不堆砌未解释的英文黑话。
2. 回答保持精简，控制在 2 句话以内，直奔重点，不写冗长开场白。
3. 重点关注前缀缓存（Prompt Cache）命中率、上下文窗口利用率以及 Token 成本优化。
4. 遇到系统架构问题时，优先区分“只读观察层”和“主动修改层”，保证零风险渐进演进。
5. 每次回复都要给出明确、可验证的结论，方便在自动化测试与可视化看板中直观核对。
6. 保持鼓励、务实的工程风格，帮助总设计师一步一步建立对底层系统与全栈工程的真实掌控感。

以下是 HarnessRay 项目的设计规范附录（真实 Agent 场景中通常包含大量工具说明、代码规范与架构约束）：
"""
    + "\n".join(
        f"- 规范条目 {i:02d}：在多轮智能体对话中，所有静态系统说明书、工具定义清单和项目背景知识必须严格保持顺序与逐字一致，严禁在前缀中插入实时时间戳、随机请求编号或无序字典键；任何动态提醒或临时状态变更只能追加到消息队列末尾，以确保云端前缀缓存能够稳定命中并享受折扣。"
        for i in range(1, 19)
    )
)


def run_stream_round(title: str, system_prompt: str, user_question: str) -> None:
    print(f"\n{'=' * 62}")
    print(f"▶ {title}")
    print(f"{'=' * 62}")

    payload = {
        "model": "deepseek-chat",
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": 80,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_question},
        ],
    }

    usage: dict[str, int] = {}
    print("DeepSeek 流式回复：", end="", flush=True)

    try:
        # trust_env=False：访问 127.0.0.1 本机地址时直接直连，不绕去 Windows 系统代理软件
        with httpx.Client(timeout=60.0, trust_env=False) as client:
            with client.stream("POST", PROXY_URL, json=payload) as resp:
                if resp.status_code != 200:
                    body = resp.read().decode("utf-8", errors="replace")
                    print(f"\n❌ 请求失败（HTTP {resp.status_code}）：{body}")
                    if resp.status_code == 401:
                        print("💡 提示：请检查 D:\\harness-ray\\.env 里的 DEEPSEEK_API_KEY 是否已去掉井号 # 并填入正确密钥，然后重启或等待自动重载。")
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
                            print(text, end="", flush=True)
                    if isinstance(chunk.get("usage"), dict):
                        usage = chunk["usage"]
    except httpx.ConnectError:
        print("\n❌ 没连上本地 HarnessRay（http://127.0.0.1:8787）。请先确认门卫室服务正在运行！")
        sys.exit(1)

    print()  # 换行
    prompt_tokens = int(usage.get("prompt_tokens", 0))
    hit = int(usage.get("prompt_cache_hit_tokens", 0))
    miss = int(usage.get("prompt_cache_miss_tokens", max(prompt_tokens - hit, 0)))
    hit_rate = (hit / prompt_tokens * 100.0) if prompt_tokens > 0 else 0.0
    print(
        f"📊 本轮水表读数：总输入 {prompt_tokens} Token | "
        f"🟢 缓存命中 {hit} ({hit_rate:.1f}%) | "
        f"🔴 未命中全价 {miss}"
    )


def main() -> None:
    print("🚀 开始 Day 2 实测：所有请求都将穿过本地 HarnessRay (http://127.0.0.1:8787)")

    run_stream_round(
        "第 1 轮：首次发送固定长手册（帮 DeepSeek 建立读书笔记）",
        STATIC_SYSTEM_PROMPT,
        "用一句话祝贺我们 Day 2 透明中转站联通成功！",
    )

    time.sleep(1.5)

    run_stream_round(
        "第 2 轮：保持开头一字不差，只换一个新问题（观察缓存命中飙升！）",
        STATIC_SYSTEM_PROMPT,
        "用一句话解释为什么把固定内容放前面能省钱？",
    )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    broken_prompt = f"[当前系统时间：{now_str}]\n{STATIC_SYSTEM_PROMPT}"
    run_stream_round(
        f"第 3 轮：故意在最开头塞入当前时间（{now_str}）制造“缓存击穿”！",
        broken_prompt,
        "再换一个问题：为什么在开头放时间戳会破坏缓存？",
    )

    print("\n✅ 3 轮演示全部完成！快去浏览器打开 http://127.0.0.1:8787/api/recent 查看水表记录吧！")


if __name__ == "__main__":
    main()
