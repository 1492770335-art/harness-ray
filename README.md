# HarnessRay

**Agent Harness X-Ray & Active Context Compaction Proxy**
（装在 AI 助手与大模型之间的「智能体检仪 + 主动瘦身阀」）

> 逆向对标 **Claude Code Harness** 与 **Manus Context Engine** 的核心上下文工程机制。只需把任意 AI Agent 的 `BASE_URL` 改一行指向本地 `HarnessRay`，零代码侵入即可实时透视**前缀缓存静默击穿**、**真实 Token 账单与冤枉钱**以及**上下文肥肉膨胀**。

---

## 核心解决哪两大隐形痛点？

1. **Prompt Cache 静默击穿（Silent Cache Busting）**：
   系统提示词开头塞入动态时间戳、UUID 随机编号、工具定义顺序洗牌或中途修改前排消息，都不会触发任何报错，却会让云端前缀缓存（Prompt Cache）瞬间失效，导致输入账单暴涨 **3–50 倍**。
2. **Context Rot（上下文腐烂）**：
   多轮工具调用（如 `grep`、测试日志、网页抓取）持续往上下文窗口塞入数千 Token 的冗余输出，稀释模型注意力，拖慢响应并推高成本。

---

## 系统全景架构

```mermaid
flowchart LR
    Agent["任意 AI Agent / 脚本 (改一行 BASE_URL)"]
    Proxy["HarnessRay 透明流式代理 (FastAPI + HTTPX · 端口 8787)"]
    Valve["可选瘦身阀 · 稳定工具顺序与卸载旧日志"]
    Local["本地日志 data/offload/"]
    LLM["上游大模型 API (DeepSeek / OpenAI 兼容)"]
    DB["SQLite WAL 永久账本 (exchanges + exchange_payloads)"]
    XRay["X-Ray LCP 前缀断口与肥肉诊断引擎 (xray.py)"]
    UI["TypeScript + React 可视化监控大屏 (Vite · 端口 5173)"]

    Agent -->|"POST /v1/chat/completions"| Proxy
    Proxy -->|"默认原始字节透传"| LLM
    Proxy -->|"主动模式"| Valve
    Valve -->|"先保存原文"| Local
    Valve -->|"转发精简请求"| LLM
    LLM -->|"边写边吐 + 真实缓存用量"| Proxy
    Proxy -->|"记录实际转发内容与费用"| DB
    DB --> XRay
    XRay --> UI
```

---

## Week 1 已落地能力（只看不改 · 零风险体检仪）

- **零缓冲透明流式代理**（[proxy.py](backend/harnessray/proxy.py)）：兼容 OpenAI / DeepSeek `/v1/*` 与 `/chat/completions`，支持 SSE 流式与普通响应，自动提取 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`（同时兼容 OpenAI 与 Anthropic 缓存字段）。
- **生产级 SQLite 永久账本**（[storage.py](backend/harnessray/storage.py)）：WAL 并发防锁表、`busy_timeout=5000`、冷热分表（轻流水 `exchanges` + 重原文 `exchange_payloads`）、`schema_migrations` 版本演进、参数化防注入与外键约束。
- **真实账单与冤枉钱核算**（[pricing.py](backend/harnessray/pricing.py)）：内置 DeepSeek 官方高峰/非高峰半价时段及缓存命中/未命中价目表，精准算出实花、靠缓存省下的钱与可避免冤枉钱。
- **X-Ray 前缀断口与肥肉诊断引擎**（[xray.py](backend/harnessray/xray.py)）：按 `tools -> messages` 真实顺序做字符级 LCP（最长公共前缀）比对，自动识别 **6 类常见击穿元凶**（动态时间戳、随机编号、工具顺序洗牌、工具定义改动、系统守则改写、历史消息抽删），内置云端兜底防误报机制与角色级上下文肥肉占比分析。
- **TypeScript + React 透明玻璃监控大屏**（[frontend/](frontend/)）：顶部 4 项总账 KPI、左侧红绿命中率时间轴、右侧红绿灯破案横幅、前缀积木块热力带、字符级“绿 → 红”断口显微镜、手动对照基准切换与肥肉占比条。

---

## Phase 2 · 看清哪句话多花了钱

1. 在**对话时间轴**点选一轮。默认对照同一路径的上一笔成功请求，也可以手动选择同一会话的基准。**仅看异常与浪费**从最近 50 笔筛出请求失败、有输入但命中率低于 50%、或存在未命中差价的记录。差价是可能多付的上限，首轮冷启动和正常追加也会产生差价。
2. **对话气泡**自动定位到首处分叉，标出具体字符和对照轮原文。工具清单发生变化时单独展示工具定义。缓存击穿以及单条占上下文超过 40% 的消息会有红框。占比按字符数计算，分母包括工具定义。长消息可展开，体积大本身不代表缓存击穿。
3. **月度人民币放大镜**可切换每天 50、200、1000 轮，默认 200 轮。分别用本轮可避免浪费（`avoidable_waste_usd`）与缓存已省金额（`saved_by_cache_usd`）乘以日均轮数、30 天和固定汇率 7.2。例如本轮可避免 0.00025 美元，每天 200 轮约合每月 10.80 元。该估算假设每轮都与本轮相似，实际费用以服务商账单为准。

## 主动瘦身阀 MVP

默认**只看不改**，请求体按原始字节转发。在看板顶部点击开关，看到**主动瘦身阀已开启**后，新请求按当前策略处理。再次点击可关闭。切换不会改变已开始的请求，配置只保存在当前后端进程内，重启恢复默认值。建议在本机用单进程运行，避免把账本和开关接口暴露到公网。

| 配置项 | 默认值 | 作用 |
| --- | --- | --- |
| `enabled` | `false` | 总开关，关闭时两项策略均不生效 |
| `stabilize_tools` | `true` | 按函数名稳定排序 `tools`，同名工具保持相对顺序 |
| `offload_large_tool_outputs` | `true` | 将非末尾的超长 `tool` 纯文本消息保存到本机，转发取件码和前 200 个字符 |
| `offload_char_threshold` | `2500` | 正整数字符数，严格超过才处理。最后一条消息始终保留 |

**取回原文**时，找到气泡中的取件码，在本机打开 `data/offload/<取件码>.txt`。如自定义了账本路径，日志位于账本同级的 `offload/` 目录。文件使用 UTF-8 明文保存，相同原文复用同一取件码。默认 `data/` 已被 Git 忽略，使用自定义目录时也请妥善保护日志。保存失败或替换后不够精简时保留原文。

**开启前请留意**，模型只会收到旧日志的预览和取件码，无法自动取回本机文件，可能遗漏预览以外的细节。依赖完整历史输出时可单独关闭卸载。切换策略可能改变首轮前缀。详情与诊断展示实际转发的内容，开启后上游响应的 `X-HarnessRay-Saved-Chars` 头给出本轮卸载净减少的字符数，不能直接换算成节省的词元数。

### 运行时接口

`GET /api/valve/config` 返回完整配置。`POST /api/valve/config` 接收 JSON，未提交的字段保持不变，返回更新后的完整配置。无效字段或错误类型返回 422。

使用 PowerShell 查看、开启、关闭瘦身阀，按需执行对应命令。

```powershell
$uri = "http://127.0.0.1:8787/api/valve/config"
Invoke-RestMethod -Uri $uri

# 开启工具排序与旧日志卸载
Invoke-RestMethod -Uri $uri -Method Post -ContentType "application/json" -Body '{"enabled":true,"stabilize_tools":true,"offload_large_tool_outputs":true}'

# 恢复只看不改
Invoke-RestMethod -Uri $uri -Method Post -ContentType "application/json" -Body '{"enabled":false}'
```

---

## 快速启动

### 1. 配置本地密钥（绝不入库、绝不上传）

复制 `.env.example` 为 `.env`（已被 `.gitignore` 屏蔽），填入你的 DeepSeek API Key：

```env
HARNESSRAY_HOST=127.0.0.1
HARNESSRAY_PORT=8787
HARNESSRAY_UPSTREAM_BASE_URL=https://api.deepseek.com
DEEPSEEK_API_KEY=sk-你的密钥
```

### 2. 启动 Python 后端门卫室（端口 `8787`）

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn harnessray.main:app --host 127.0.0.1 --port 8787 --reload --reload-dir harnessray
```

### 3. 启动 React 透明玻璃大屏（端口 `5173`）

```powershell
cd frontend
npm.cmd run dev
```

打开浏览器访问：
- **可视化 X-Ray 看板**：`http://127.0.0.1:5173/`
- **后端状态页与接口文档**：`http://127.0.0.1:8787/` 与 `http://127.0.0.1:8787/docs`

### 4. 接入任意 AI 助手或运行内置实测剧本

把你的 AI 助手或 SDK 的 `BASE_URL` 指向 `http://127.0.0.1:8787/v1` 即可。也可以直接运行我们内置的实测脚本：

```powershell
# 剧本 1：3 轮经典对比（冷启动 -> 86.7% 缓存命中 -> 开头加时间戳瞬间击穿归零）
cd backend
.\.venv\Scripts\python.exe scripts\demo_deepseek_cache.py

# 剧本 2：4 轮 Coding Agent 工具调用实战（巨型 100 行报错日志肥肉 + 工具洗牌风险检测）
.\.venv\Scripts\python.exe scripts\demo_agent_workflow.py
```

> **Windows 代理小贴士**：若本机开启了全局代理软件（如 Clash/VPN），使用 Python `httpx` 访问本地 `127.0.0.1:8787` 时请设置 `trust_env=False`（或将 `127.0.0.1,localhost` 加入 `NO_PROXY`），避免本机流量被系统代理拦截返回 `502`。

---

## 项目目录结构

```text
harness-ray/
├── backend/
│   ├── harnessray/
│   │   ├── config.py      # 统一配置中心（支持 .env 密钥热读取）
│   │   ├── main.py        # FastAPI 应用入口与诊断 REST 接口
│   │   ├── proxy.py       # 零缓冲透明 HTTP/SSE 流式代理引擎
│   │   ├── valve.py       # 运行时开关、工具排序和旧日志本地卸载
│   │   ├── pricing.py     # DeepSeek 高峰/非高峰及缓存价目核算器
│   │   ├── storage.py     # SQLite WAL 冷热分表永久账本
│   │   └── xray.py        # LCP 前缀断口引擎与上下文肥肉体检器
│   ├── scripts/           # 实测演示与终端 X-Ray 报告脚本
│   ├── tests/             # Pytest 自动化质检套件
│   └── pyproject.toml
├── frontend/              # Vite + React + TypeScript 可视化大屏
├── .env.example
└── README.md
```

---

## 演进路线图（Roadmap）

- [x] **Week 1（已完成）**：透明流式代理 + SQLite WAL 永久账本 + 真实账单核算 + LCP 前缀断口 X-Ray 引擎 + React 红绿透视看板
- [x] **Phase 2 MVP** 已支持对话气泡、月度人民币估算、异常筛选、工具稳定排序和旧日志卸载
- [ ] **Phase 2 后续** 动态提醒后置、结构化交接单和缓存盈亏平衡评估
- [ ] **Phase 3（仿真与开源发布）**：离线 What-If 压缩策略仿真回放器 + 公开 Agent 轨迹 Benchmark 评测报告 + Docker / PyPI 一键分发
