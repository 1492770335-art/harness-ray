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
    LLM["上游大模型 API (DeepSeek / OpenAI 兼容)"]
    DB["SQLite WAL 永久账本 (exchanges + exchange_payloads)"]
    XRay["X-Ray LCP 前缀断口与肥肉诊断引擎 (xray.py)"]
    UI["TypeScript + React 可视化监控大屏 (Vite · 端口 5173)"]

    Agent -->|"POST /v1/chat/completions"| Proxy
    Proxy -->|"零缓冲流式转发 (SSE)"| LLM
    LLM -->|"边写边吐 + 真实缓存用量"| Proxy
    Proxy -->|"容错异步落盘 + 计费"| DB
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
- [ ] **Phase 2（主动瘦身阀）**：可开关的主动上下文压缩中间件——Tier 1 大体积工具输出本地卸载换“取件码”、Tier 2 前缀稳定化（工具排序 + 动态提醒后置）、Tier 3 阈值触发结构化交接单（Compaction Contract）+ 缓存盈亏平衡算账刹车
- [ ] **Phase 3（仿真与开源发布）**：离线 What-If 压缩策略仿真回放器 + 公开 Agent 轨迹 Benchmark 评测报告 + Docker / PyPI 一键分发
