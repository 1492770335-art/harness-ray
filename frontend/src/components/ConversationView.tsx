import { useLayoutEffect, useRef, useState } from "react";
import type { ExchangeDetail, FirstDiffInfo, PrefixDiagnosis, PrefixSegmentReport } from "../types";

export const roleLabels: Record<string, string> = {
  system: "系统指令", user: "用户", assistant: "助手", tool: "工具返回", tool_schema: "工具定义",
};

function textOf(value: unknown): string {
  if (value == null) return "";
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function Divergence({ diff }: { diff: FirstDiffInfo }) {
  // 直接展示后端按字符截取的片段，避免表情符号和多模态内容使浏览器下标偏移。
  const [first, ...rest] = Array.from(diff.curr_snippet);
  return (
    <div className="bubble-diff">
      {diff.char_offset_in_segment > 80 && "…"}{diff.matched_prefix_tail}
      <mark>{first === "\n" ? "↵" : first === " " ? "空格" : first || "本轮在此结束"}</mark>
      {rest.join("")}
      <div className="previous-text">对照轮此处为「{diff.prev_snippet || "已结束"}」</div>
    </div>
  );
}

interface BubbleProps {
  segment: PrefixSegmentReport;
  number: number;
  text: string;
  total: number;
  diff: FirstDiffInfo | null;
  busted: boolean;
}

function Bubble({ segment, number, text, total, diff, busted }: BubbleProps) {
  const [expanded, setExpanded] = useState(false);
  const share = total ? segment.chars / total * 100 : 0;
  const huge = share > 40;
  const alert = huge || (diff && busted);
  const long = text.length > 240 || text.split("\n", 6).length > 5;
  const preview = long && !expanded
    ? Array.from(text.slice(0, 500)).slice(0, 220).join("").split("\n", 5).join("\n") + "…"
    : text;
  return (
    <article className={`bubble ${segment.role === "user" ? "mine" : ""} ${alert ? "alert" : ""}`}
      data-diff={diff ? true : undefined} data-huge={huge ? true : undefined}>
      <header>
        <b>{roleLabels[segment.role] || "其他消息"} · 第 {number} 条</b>
        {diff && <strong className={busted ? "loss" : "risk"}>
          {busted ? "缓存击穿" : "前缀变化"} · 第 {diff.char_offset_in_segment + 1} 字
        </strong>}
        {huge && <strong className="loss">{segment.role === "tool_schema" ? "巨型工具定义" : "巨型消息"}</strong>}
        <span>{segment.chars.toLocaleString()} 字 · 占 {share.toFixed(1)}%</span>
      </header>
      {diff && <Divergence diff={diff} />}
      {(!diff || expanded) && <div className="bubble-body">{preview || "（没有文本）"}</div>}
      {(long || diff) && text && (
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? "收起全文" : "展开全文"}
        </button>
      )}
    </article>
  );
}

interface ConversationProps {
  diagnosis: PrefixDiagnosis;
  detail: ExchangeDetail | null;
  failed: boolean;
}

export function ConversationView({ diagnosis, detail, failed }: ConversationProps) {
  const list = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const box = list.current;
    if (!box) return;
    const target = box.querySelector<HTMLElement>("[data-diff]") ?? box.querySelector<HTMLElement>("[data-huge]");
    box.scrollTop = target ? Math.max(0, target.offsetTop - 8) : 0;
  }, [diagnosis, detail]);

  const body = detail?.request_body;
  const messages = Array.isArray(body?.messages)
    ? body.messages.filter((msg) => msg && typeof msg === "object" && !Array.isArray(msg)) : [];
  const tools = Array.isArray(body?.tools) ? body.tools : [];
  const busted = diagnosis.verdict === "prefix_busted";
  const first = busted || diagnosis.verdict === "prefix_risk_but_hit" ? diagnosis.first_diff : null;
  const total = diagnosis.context_bloat.total_chars;
  // 诊断会先列出工具定义。工具区分叉单独显示，不能把它算到第一条对话上。
  const schemaDiff = first && first.segment_index < tools.length ? first : null;

  return (
    <section className="section-block conversation">
      <div className="section-heading">
        <h3>对话气泡透视{detail && ` · ${messages.length} 条消息`}</h3>
        <span className="panel-hint">红框标出击穿位置和占上下文超过 40% 的消息</span>
      </div>
      {failed ? <div role="alert">无法读取对话原文，请点击“立即刷新”重试。</div>
        : !detail ? "正在读取原文…"
        : !messages.length && !schemaDiff ? "本轮没有对话消息。"
        : <div className="bubble-list" ref={list}>
          {schemaDiff && <Bubble segment={diagnosis.segments[schemaDiff.segment_index]}
            number={schemaDiff.segment_index + 1} text={textOf(tools[schemaDiff.segment_index])}
            total={total} diff={schemaDiff} busted={busted} />}
          {messages.map((message, index) => {
            const slot = tools.length + index;
            const segment = diagnosis.segments[slot];
            if (!segment) return null;
            const text = [textOf(message.content), message.tool_calls && textOf(message.tool_calls)]
              .filter(Boolean).join("\n");
            return <Bubble key={index} segment={segment} number={index + 1} text={text}
              total={total} diff={first?.segment_index === slot ? first : null} busted={busted} />;
          })}
        </div>}
    </section>
  );
}
