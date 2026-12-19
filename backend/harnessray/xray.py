"""HarnessRay 前缀缓存 X-Ray 诊断引擎（Day 4 核心）：

用大白话讲，它专门干两件事：
1. “大家来找茬”（LCP 最长公共前缀比对）：把本轮请求和上一轮请求按大模型真实的阅读顺序
   （工具清单 tools -> 系统说明书 system -> 历史对话 messages）逐段、逐字对齐比对，
   精准抓出“从哪一段、第几个字符开始对不上”，并自动识别常见元凶（时间戳、随机编号、工具洗牌等）。
2. “上下文肥肉体检”（Context Bloat Breakdown）：统计每一类角色（工具定义 / 系统守则 / 用户 /
   助手 / 工具返回日志）各占了多少桌面空间，找出最臃肿的消息。
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

# 常见导致缓存静默击穿的“动态干扰物”正则模式
TIMESTAMP_RE = re.compile(
    r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}|\d{1,2}:\d{2}(:\d{2})?|当前(?:系统)?时间|timestamp|utc)",
    re.IGNORECASE,
)
UUID_OR_ID_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|"
    r"(?:request|trace|session|run|trace)_?id\s*[:=]\s*['\"]?[A-Za-z0-9_-]{6,})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PrefixSegment:
    """按大模型真实阅读顺序切分出的单个“前缀积木块”。"""

    kind: str  # "tool" 或 "message"
    role: str  # "tool_schema" / "system" / "user" / "assistant" / "tool"
    index: int  # 在 tools 或 messages 数组里的序号
    label: str  # 人类可读标签，例如 "messages[0] (system)"
    text: str  # 规范化后的纯文本内容（用于精确逐字比对）
    tool_name: str = ""  # 若是工具定义，记录工具名（用于检测“工具顺序乱跳”）


def _stringify_content(content: Any) -> str:
    """把 OpenAI/DeepSeek 消息里的 content（可能是字符串或多模态数组）转成稳定可比对文本。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return json.dumps(content, ensure_ascii=False, sort_keys=True)


def extract_prefix_segments(request_body: dict[str, Any] | None) -> list[PrefixSegment]:
    """按大模型云端计算 KV 前缀缓存的真实顺序提取积木块：tools -> messages。"""
    if not isinstance(request_body, dict):
        return []

    segments: list[PrefixSegment] = []

    # 1. 最前排：工具清单（tools）
    tools = request_body.get("tools")
    if isinstance(tools, list):
        for idx, tool in enumerate(tools):
            tool_name = ""
            if isinstance(tool, dict):
                fn = tool.get("function")
                if isinstance(fn, dict) and fn.get("name"):
                    tool_name = str(fn["name"])
                elif tool.get("name"):
                    tool_name = str(tool["name"])
            # 刻意保留原始键序（sort_keys=False），因为键序变动本身也可能改变序列化前缀
            serialized = json.dumps(tool, ensure_ascii=False)
            label = f"tools[{idx}] ({tool_name})" if tool_name else f"tools[{idx}]"
            segments.append(
                PrefixSegment(
                    kind="tool",
                    role="tool_schema",
                    index=idx,
                    label=label,
                    text=serialized,
                    tool_name=tool_name,
                )
            )

    # 2. 紧随其后：对话消息队列（messages，通常 messages[0] 是 system 上岗守则）
    messages = request_body.get("messages")
    if isinstance(messages, list):
        for idx, msg in enumerate(messages):
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role") or "unknown")
            body_text = _stringify_content(msg.get("content"))

            # 如果包含工具调用声明（tool_calls），也一并计入前缀文本
            if msg.get("tool_calls"):
                tc_text = json.dumps(msg["tool_calls"], ensure_ascii=False)
                body_text = f"{body_text}\n[tool_calls]: {tc_text}" if body_text else f"[tool_calls]: {tc_text}"

            # 保留 tool_call_id / name 等影响前缀的关键字段
            extra_parts: list[str] = []
            if msg.get("name"):
                extra_parts.append(f"name={msg['name']}")
            if msg.get("tool_call_id"):
                extra_parts.append(f"tool_call_id={msg['tool_call_id']}")
            header = f"{role}({', '.join(extra_parts)})" if extra_parts else role

            segments.append(
                PrefixSegment(
                    kind="message",
                    role=role,
                    index=idx,
                    label=f"messages[{idx}] ({header})",
                    text=body_text,
                )
            )

    return segments


def _common_prefix_len(a: str, b: str) -> int:
    """计算两段字符串从第 0 个字开始连续一模一样的长度（LCP）。"""
    limit = min(len(a), len(b))
    i = 0
    while i < limit and a[i] == b[i]:
        i += 1
    return i


def analyze_context_bloat(request_body: dict[str, Any] | None) -> dict[str, Any]:
    """上下文肥肉体检：看清每个角色占了桌面多大地方，揪出最臃肿的 Top 5 消息。"""
    segments = extract_prefix_segments(request_body)
    total_chars = sum(len(seg.text) for seg in segments)

    by_role: dict[str, dict[str, Any]] = {}
    ranked: list[dict[str, Any]] = []

    for seg in segments:
        chars = len(seg.text)
        entry = by_role.setdefault(
            seg.role,
            {"role": seg.role, "count": 0, "chars": 0, "share_pct": 0.0},
        )
        entry["count"] += 1
        entry["chars"] += chars
        ranked.append(
            {
                "label": seg.label,
                "role": seg.role,
                "chars": chars,
                "share_pct": round((chars / total_chars * 100.0), 1) if total_chars > 0 else 0.0,
                "preview": seg.text[:100].replace("\n", " "),
            }
        )

    for entry in by_role.values():
        entry["share_pct"] = (
            round((entry["chars"] / total_chars * 100.0), 1) if total_chars > 0 else 0.0
        )

    breakdown = sorted(by_role.values(), key=lambda x: x["chars"], reverse=True)
    heaviest = sorted(ranked, key=lambda x: x["chars"], reverse=True)[:5]

    return {
        "total_segments": len(segments),
        "total_chars": total_chars,
        "by_role": breakdown,
        "heaviest_segments": heaviest,
    }


def _classify_divergence(
    *,
    prev_segments: list[PrefixSegment],
    curr_segments: list[PrefixSegment],
    diff_seg_idx: int,
    prev_snippet: str,
    curr_snippet: str,
    is_tail_only: bool,
) -> tuple[str, str, str, str]:
    """根据断口位置和文本特征，自动识别“缓存击穿元凶”并给出大白话修复建议。"""
    if is_tail_only:
        return (
            "normal_tail_change",
            "前排固若金汤，变化都在队尾",
            "工具清单、系统守则和前面的历史对话都保持逐字一致，只有队尾的新问题/新追加内容发生了变化，这是最健康的上下文排列方式。",
            "保持当前习惯即可！如果命中率仍偏低，通常是首轮冷启动、前缀总字数尚未达到起存门槛，或距上一轮已超过云端缓存保质期。",
        )

    curr_seg = curr_segments[diff_seg_idx] if diff_seg_idx < len(curr_segments) else None
    prev_seg = prev_segments[diff_seg_idx] if diff_seg_idx < len(prev_segments) else None
    sample_text = f"{curr_snippet}\n{prev_snippet}"

    # 1. 工具区出问题：进一步区分“工具顺序乱跳”还是“工具定义改动”
    if (curr_seg and curr_seg.kind == "tool") or (prev_seg and prev_seg.kind == "tool"):
        prev_tool_names = [s.tool_name for s in prev_segments if s.kind == "tool"]
        curr_tool_names = [s.tool_name for s in curr_segments if s.kind == "tool"]
        if (
            prev_tool_names
            and len(prev_tool_names) == len(curr_tool_names)
            and sorted(prev_tool_names) == sorted(curr_tool_names)
            and prev_tool_names != curr_tool_names
        ):
            return (
                "tool_order_shuffled",
                "工具清单顺序乱跳（Tool Order Shuffled）",
                "两轮传给大模型的工具其实一模一样，只是排队顺序被打乱了！前缀缓存只认严格顺序，顺序一换，整段工具清单和后面的对话全部作废重算。",
                "在发送请求前，把 tools 工具数组固定按工具名称字母顺序排序（如 sorted(tools, key=...)），确保每次排队一模一样。",
            )
        return (
            "tool_schema_changed",
            "工具定义发生变动（Tool Schema Changed）",
            "位于最前排的工具定义在两轮之间发生了增删或文字修改，导致从这个工具往后的全部前缀缓存失效。",
            "尽量在会话全程保持完整且固定的工具清单；如果某轮不想让模型调用某个工具，建议在末尾消息中提醒限制，不要中途删改前排工具定义。",
        )

    # 2. 检查是否混入了动态时间戳
    if TIMESTAMP_RE.search(sample_text):
        where = curr_seg.label if curr_seg else "前排内容"
        return (
            "timestamp_in_prefix",
            "前排塞了会跳动的动态时间戳！",
            f"在 {where} 中发现了随时间变化的内容（日期/时刻）。前缀缓存像多米诺骨牌，开头哪怕只变 1 个秒数，后面整本几千字的缓存笔记都会瞬间报废重算！",
            "把当前时间、日期等动态信息从系统守则（system）开头删掉，改为追加到最新一条 user 消息的末尾，即可立即恢复高缓存命中率。",
        )

    # 3. 检查是否混入了随机 ID / Session ID
    if UUID_OR_ID_RE.search(sample_text):
        where = curr_seg.label if curr_seg else "前排内容"
        return (
            "dynamic_id_in_prefix",
            "前排混入了每次变化的随机编号！",
            f"在 {where} 中检测到了类似 UUID / Session ID / Request ID 的动态标识符，导致每次请求的前缀都不一致。",
            "把每次都会变化的请求编号、会话 ID 移到 HTTP 请求头或消息队尾，不要拼在系统说明书或前排历史消息里。",
        )

    # 4. 系统守则被中途改写
    if curr_seg and curr_seg.role == "system":
        return (
            "system_prompt_mutated",
            "系统说明书（System Prompt）被中途改动！",
            f"{curr_seg.label} 在两轮之间发生了内容变更。因为系统说明书排在对话最前面，改它一个标点都会导致后面所有历史对话的缓存同时失效。",
            "把固定不变的身份与规则留在 system 守则里；临时补充的要求、动态上下文或阶段提示，请作为新消息追加到对话末尾。",
        )

    # 5. 中间历史对话被改写或抽删
    where = curr_seg.label if curr_seg else (prev_seg.label if prev_seg else "历史消息")
    return (
        "history_mutated",
        "前排历史消息被中途修改或抽删！",
        f"位于队尾之前的 {where} 与上一轮不一致。对话进行中修改或提前删改旧消息会直接切断前缀缓存，反而可能让当轮账单更贵。",
        "正常对话过程中坚持“只往后追加（Append-Only）”；如需清理超大旧工具输出，应等到缓存过期或达到压缩阈值时统一打包处理。",
    )


def diagnose_prefix_diff(
    curr_detail: dict[str, Any],
    prev_detail: dict[str, Any] | None,
) -> dict[str, Any]:
    """核心 X-Ray 体检函数：对比当前请求与上一笔基准请求，输出完整诊断报告。"""
    curr_body = curr_detail.get("request_body")
    curr_segments = extract_prefix_segments(curr_body)
    bloat = analyze_context_bloat(curr_body)
    curr_total_chars = bloat["total_chars"]

    curr_hit_tokens = int(curr_detail.get("cache_hit_tokens") or 0)
    curr_hit_rate = float(curr_detail.get("cache_hit_rate") or 0.0)
    curr_model = str(curr_detail.get("model") or "")

    base_report: dict[str, Any] = {
        "curr_request_id": curr_detail.get("request_id"),
        "prev_request_id": prev_detail.get("request_id") if prev_detail else None,
        "curr_model": curr_model,
        "prev_model": str(prev_detail.get("model") or "") if prev_detail else None,
        "actual_cache_hit_tokens": curr_hit_tokens,
        "actual_cache_hit_rate_pct": curr_hit_rate,
        "actual_cost_usd": float(curr_detail.get("actual_cost_usd") or 0.0),
        "saved_by_cache_usd": float(curr_detail.get("saved_by_cache_usd") or 0.0),
        "potential_waste_usd": float(curr_detail.get("potential_waste_usd") or 0.0),
        "context_bloat": bloat,
    }

    # 情况 0：没有上一笔记录可对照
    if prev_detail is None:
        return {
            **base_report,
            "verdict": "no_baseline",
            "verdict_label": "⚪ 首笔基准记录",
            "cause_code": "first_request",
            "cause_title": "账本中的第一笔对话，暂无上一轮可比对",
            "cause_explanation_zh": "这笔请求将作为后续对话的对照基准（冷启动建读书笔记）。再发下一轮对话后，体检仪就会自动开始逐字找茬。",
            "advice_zh": "继续发送第 2 轮对话即可看到前后对比诊断。",
            "matched_chars": 0,
            "curr_total_chars": curr_total_chars,
            "lcp_ratio_pct": 0.0,
            "avoidable_waste_usd": 0.0,
            "first_diff": None,
            "segments": [
                {
                    "label": s.label,
                    "role": s.role,
                    "chars": len(s.text),
                    "matched_chars": 0,
                    "status": "baseline",
                }
                for s in curr_segments
            ],
        }

    # 情况 1：两轮切换了不同模型
    prev_model = str(prev_detail.get("model") or "")
    if curr_model and prev_model and curr_model != prev_model:
        return {
            **base_report,
            "verdict": "model_changed",
            "verdict_label": "🟠 切换了模型",
            "cause_code": "model_changed",
            "cause_title": f"模型从 {prev_model} 切换为 {curr_model}",
            "cause_explanation_zh": "不同大模型各自维护独立的前缀缓存池，切换模型后无法复用上一轮的缓存笔记。",
            "advice_zh": "如果只是连续多轮常规对话，保持使用同一个模型才能吃到前缀缓存折扣。",
            "matched_chars": 0,
            "curr_total_chars": curr_total_chars,
            "lcp_ratio_pct": 0.0,
            "avoidable_waste_usd": 0.0,
            "first_diff": None,
            "segments": [
                {
                    "label": s.label,
                    "role": s.role,
                    "chars": len(s.text),
                    "matched_chars": 0,
                    "status": "diverged",
                }
                for s in curr_segments
            ],
        }

    # 情况 2：同模型，开始逐段、逐字做 LCP 最长公共前缀比对！
    prev_segments = extract_prefix_segments(prev_detail.get("request_body"))
    segment_reports: list[dict[str, Any]] = []
    matched_chars = 0
    first_diff: dict[str, Any] | None = None
    diff_seg_idx: int | None = None
    prev_snippet = ""
    curr_snippet = ""
    matched_prefix_tail = ""

    min_len = min(len(prev_segments), len(curr_segments))
    for i in range(min_len):
        p_seg = prev_segments[i]
        c_seg = curr_segments[i]

        if first_diff is not None:
            # 一旦前面已经断了，后面的积木块在前缀缓存眼里全部作废
            segment_reports.append(
                {
                    "label": c_seg.label,
                    "role": c_seg.role,
                    "chars": len(c_seg.text),
                    "matched_chars": 0,
                    "status": "invalidated_after_diff",
                }
            )
            continue

        same_slot = p_seg.kind == c_seg.kind and p_seg.role == c_seg.role
        if same_slot and p_seg.text == c_seg.text:
            matched_chars += len(c_seg.text)
            segment_reports.append(
                {
                    "label": c_seg.label,
                    "role": c_seg.role,
                    "chars": len(c_seg.text),
                    "matched_chars": len(c_seg.text),
                    "status": "matched",
                }
            )
            continue

        # 抓到了第一个分叉点！
        diff_seg_idx = i
        local_lcp = _common_prefix_len(p_seg.text, c_seg.text) if same_slot else 0
        global_offset = matched_chars + local_lcp
        matched_chars += local_lcp

        matched_prefix_tail = c_seg.text[max(0, local_lcp - 80) : local_lcp]
        prev_snippet = p_seg.text[local_lcp : local_lcp + 140]
        curr_snippet = c_seg.text[local_lcp : local_lcp + 140]

        first_diff = {
            "segment_index": i,
            "segment_label": c_seg.label,
            "prev_segment_label": p_seg.label,
            "char_offset_in_segment": local_lcp,
            "global_char_offset": global_offset,
            "matched_prefix_tail": matched_prefix_tail,
            "prev_snippet": prev_snippet,
            "curr_snippet": curr_snippet,
        }
        segment_reports.append(
            {
                "label": c_seg.label,
                "role": c_seg.role,
                "chars": len(c_seg.text),
                "matched_chars": local_lcp,
                "status": "diverged",
            }
        )

    # 处理本轮新增追加在队尾的积木块
    if len(curr_segments) > min_len:
        for i in range(min_len, len(curr_segments)):
            c_seg = curr_segments[i]
            if first_diff is None:
                diff_seg_idx = i
                first_diff = {
                    "segment_index": i,
                    "segment_label": c_seg.label,
                    "prev_segment_label": None,
                    "char_offset_in_segment": 0,
                    "global_char_offset": matched_chars,
                    "matched_prefix_tail": "",
                    "prev_snippet": "",
                    "curr_snippet": c_seg.text[:140],
                }
            segment_reports.append(
                {
                    "label": c_seg.label,
                    "role": c_seg.role,
                    "chars": len(c_seg.text),
                    "matched_chars": 0,
                    "status": "added" if diff_seg_idx == i else "invalidated_after_diff",
                }
            )

    lcp_ratio_pct = (
        round((matched_chars / curr_total_chars * 100.0), 1) if curr_total_chars > 0 else 0.0
    )

    # 判断分叉是不是只发生在“队尾最后一条消息”（例如只换了新问题，或单纯追加新消息）
    is_tail_only = (
        diff_seg_idx is None
        or diff_seg_idx >= len(prev_segments)
        or (
            diff_seg_idx == len(curr_segments) - 1
            and diff_seg_idx == len(prev_segments) - 1
            and curr_segments[diff_seg_idx].role == "user"
            and len(curr_segments) > 1
        )
    )

    cause_code, cause_title, cause_explanation_zh, advice_zh = _classify_divergence(
        prev_segments=prev_segments,
        curr_segments=curr_segments,
        diff_seg_idx=diff_seg_idx if diff_seg_idx is not None else len(curr_segments),
        prev_snippet=prev_snippet,
        curr_snippet=curr_snippet,
        is_tail_only=is_tail_only,
    )

    # 综合云端真实命中率 + 文本 LCP 位置，给出最终红绿灯判定（防止云端已兜底命中时误报冤枉钱）
    if is_tail_only and curr_hit_tokens > 0:
        verdict = "healthy_hit"
        verdict_label = f"🟢 健康命中（缓存复用 {curr_hit_rate:.1f}%）"
        avoidable_waste = 0.0
    elif not is_tail_only and curr_hit_rate >= 50.0:
        verdict = "prefix_risk_but_hit"
        verdict_label = f"🟡 潜在前缀风险（本次被云端兜底，仍命中 {curr_hit_rate:.1f}%）"
        avoidable_waste = 0.0
    elif not is_tail_only:
        verdict = "prefix_busted"
        verdict_label = "🔴 缓存击穿（前排内容被改动！）"
        # 前排破洞导致原本能命中的部分全部全价重算，按本轮潜在输入差价估算可避免的冤枉钱
        avoidable_waste = float(curr_detail.get("potential_waste_usd") or 0.0)
    else:
        verdict = "tail_only_change"
        verdict_label = "🟡 前排稳定（但本轮未命中云端缓存）"
        avoidable_waste = 0.0

    return {
        **base_report,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "cause_code": cause_code,
        "cause_title": cause_title,
        "cause_explanation_zh": cause_explanation_zh,
        "advice_zh": advice_zh,
        "matched_chars": matched_chars,
        "curr_total_chars": curr_total_chars,
        "lcp_ratio_pct": lcp_ratio_pct,
        "avoidable_waste_usd": round(avoidable_waste, 8),
        "first_diff": first_diff,
        "segments": segment_reports,
    }
