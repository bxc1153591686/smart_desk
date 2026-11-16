# 智服台 SmartDesk · IT 服务台智能体平台

## 项目目标
面向 IT 服务台场景的智能体平台：工单智能分派、二线有效性回填、FAQ 候选治理、RAG 知识问答与评估，
并提供 5 个智能体（ReAct / Plan & Execute / Router + Skill / RAG / LangGraph）与模型服务管理。

## 技术栈
- 前端：Vue3 + TypeScript + Element Plus
- 后端：FastAPI + SQLAlchemy 2.0 + Pydantic v2
- 数据：MySQL 8（业务库）+ Chroma（向量库）
- AI：LangChain + LangGraph + MCP，模型路由限本地 Ollama / DashScope / DeepSeek
- 可观测：LangSmith（`LANGSMITH_PROJECT=smartdesk`，APAC 端点）

## 环境与依赖安装
```bash
# 1. 安装 Python 解释器（uv sync 不会自动装解释器，必须先 install）
uv python install 3.13

# 2. 后端依赖（pyproject.toml 在 backend/ 下，必须在 backend/ 内 sync，
#    否则 uv 会在仓库根建 .venv，与后端环境打架）
cd backend && uv sync

# 3. 前端依赖（前端目录就绪后执行）
cd frontend && npm install
```
> 说明：`backend/pyproject.toml` 要求 `requires-python = ">=3.12,<3.14"`（文档二 ≥3.11 与文档三
> <3.14 的交集）。本机系统 `python` 为 3.12.15，仅用于运行 `.codebuddy/hooks/*.py` 钩子
> （标准库实现，不依赖项目环境）；业务代码一律 `uv run`。

## 数据库初始化（首次）
```bash
# 1. 建库（只建库不建表；非破坏性，IF NOT EXISTS）
mysql -uroot -p < deploy/sql/01-init-database.sql

# 2. 建表（Alembic 迁移，19 张业务表 + alembic_version）
cd backend && uv run alembic upgrade head

# 3. 只想先看 SQL 不执行（人工复核用；deploy/sql/02-schema-init.sql 是同一份渲染结果）
cd backend && uv run alembic upgrade head --sql

# 4. 种子数据：5 个内置角色 + 16 个权限码 + 权限矩阵 + 6 类字典 + 6 个演示账号
#    （幂等，可重复执行；只重置角色矩阵，不会覆盖已改过的账号密码）
mysql -uroot -p smartdesk < deploy/sql/03-seed-rbac.sql
```
> 演示账号：`admin / Admin@123`、`supervisor|frontline|secondline|viewer / Smart@123`。
> 仅限本地演示，共享环境部署前必须改密（登录页的"演示账号"快捷入口同步删除）。
> 迁移脚本在 `backend/alembic/versions/`，连接串由 `alembic/env.py` 从 `.env` 注入，
> `alembic.ini` 里的 `sqlalchemy.url` 必须留空（口令不进仓库）。
> 新增/改表流程：改 `app/models/` → `uv run alembic revision --autogenerate -m "说明"` →
> 人工检查生成的脚本 → `upgrade head`。禁止直接手改数据库。

## 启动步骤
```bash
# 环境变量（仓库根）
cp .env.example .env      # 填入本机 MySQL 口令、模型 key、LangSmith key

# 后端（工作目录 backend/）
uv run uvicorn app.main:app --reload --port 8000
# 自验：curl http://127.0.0.1:8000/health  → {"code":0,"msg":"ok","data":{"status":"up",...}}
# 文档：http://127.0.0.1:8000/docs

# 测试与静态检查（工作目录 backend/）
uv run pytest -q
uv run ruff check . && uv run ruff format --check .

# 前端（工作目录 frontend/）
npm run dev

# MCP 工具服务（阶段二起；只有要走协议时才需要单独起）
cd backend && uv run python -m app.mcp.server --port 8765
```

## 智能体平台（S8）

```bash
# 智能体运营配置 + 补充模型清单（幂等；INSERT IGNORE，不覆盖已改过的提示词）
cd backend && uv run alembic upgrade head        # 建 ai_agent_config、ai_exec_record 加 trace_spans
# 再执行 deploy/sql/05-seed-agents.sql
```

- **5 个智能体**：分派推荐（ReAct）/ FAQ 候选整理（Plan & Execute）/ 服务台总入口（Router + Skill）/
  知识问答（RAG）/ 周报分析（LangGraph）。架构、工具、确认点、流程图在
  `backend/app/agents/registry.py`——那是代码事实；`ai_agent_config` 只存启停、提示词、模型与温度，
  运营改提示词不发版，改架构必须发版。
- **工具契约**：`rag_search` / `ticket_query` / `ticket_batch_group` / `faq_propose` / `builtin_stats`。
  调用顺序是**工具归属 → 权限码 → 参数（含 reason）→ handler**：少一次校验就是越权。
  `reason` 必填——它不给人看，是让 trace 里每一步都带"为什么调这个工具"。
- **写工具只产草稿**：`faq_propose` 返回 `need_confirm=true` 的草稿，不落库；落库只走 REST，
  确认动作必须有人点一次（A-05 / C-04）。
- **执行边界**：连续工具调用上限 5 次，到顶后不再给工具、只让模型用已有观察收口
  （直接掐断会丢掉已查到的信息）；工具失败如实回"系统不可用"，不装成功。
- **可观测**：每次运行写 `ai_exec_record`（模型/耗时/工具次数/步数/状态/`langsmith_run_id`）。
  决策内容只在 LangSmith（APAC），本地只存 span 骨架（名称/类型/耗时/状态）。
  span 命名：`agent:<id>` → `llm:<用途>` / `tool:<name>` / `skill:<name>`，LangGraph 节点名即步骤名。
  未配 `LANGSMITH_API_KEY` 时 `run_id` 为空、页面显示"未接入"，不生成假 id。
- **模型服务**：`/api/v1/models` 增删改查 + 设默认 + 连通性测试。密钥只存**环境变量名**
  （`api_key_env`），运行时从 `.env` 取；默认模型全局唯一由 Service 保证，默认模型与
  被智能体引用的模型不可删。测试按真实调用路径打一次最小请求，测出来的"可用"才等于"能用"。
- **权限**：`agent:run`（跑与看记录，一线也有）、`agent:manage`（改启停与提示词）、
  `model:manage`（模型配置与测试，测试接口也挂它，避免变成任意 URL 探测口）。

## 混合检索与查询改写（阶段二）

```bash
cd backend && uv run alembic upgrade head   # biz_eval_run 加 retrieval_mode/expand_query/top1_hit，biz_eval_case 加 expected_doc
# 再执行 deploy/sql/06-seed-eval-hard-cases.sql（6 条难例：口语化/数字型号/主题相邻的资料外问题）
```

三种检索方式可在问答页与评估页直接切换，结论差异按批次落库、可用「运行记录 → 对比选中」逐条看：

| 方式 | 召回 | 融合 | 适用 |
| --- | --- | --- | --- |
| `vector` | Chroma 余弦 | — | 语义相近、用词规范的问法 |
| `hybrid` | 向量 + BM25 | RRF（只按名次） | 型号、错误码、专有名词（向量容易漏） |
| `hybrid_rerank` | 同上 | RRF → gte-rerank-v2 | 默认；重排失败自动降级为融合排序并在结果里注明 |

- **阈值口径不跟着排序换**：`RAG_MIN_SCORE` 始终是余弦口径，判定"资料是否覆盖"看候选里
  **最高**的余弦（不是第一条——重排会把低余弦片段排到第一，看第一条会误判成资料不足）。
- **重排只做微调**：最终排序用 `余弦 + 重排分`。实测 gte-rerank-v2 在这批中文短片段上分数
  只差 0.01，纯按重排分排会把余弦 0.51 的正确片段挤到第 4 位；相加后重排只能在余弦接近时
  分胜负，真正有区分度时（0.9 对 0.2）仍能翻转。
- **查询改写**：多轮追问先消解指代（"那 Mac 呢" → "Mac 电脑公司 VPN 连不上怎么排查？"），
  改写只用于检索、生成仍用原问句；评估页的「同义扩写」是另一种改写（多问句合并召回）。
  两者失败都退回原问句，note 里写明。
- **已知局限（如实写）**：当前语料只有 4 篇、20 个片段，16 条用例在三种方式下命中率都是
  16/16、首位命中都是 100%——命中率已经饱和，看不出差异。可见的差异只有上下文噪声
  （通过阈值的片段从 5 条降到 3~4 条）。要证明"混合检索更好"，需要扩到 30 篇以上带干扰
  文档的语料，这是阶段三评估收口的事，不是这里的结论。

## MCP 工具服务（阶段二）

`ticket_query` / `faq_propose` 已拆到 `backend/app/mcp/server.py`（MCP SDK 2.x，`MCPServer`）：

```bash
# 1) 起服务（只监听 127.0.0.1；输出 http://127.0.0.1:8765/mcp）
cd backend && uv run python -m app.mcp.server --port 8765
# 2) 让后端走协议，而不是进程内直调
AGENT_MCP_ENABLED=true AGENT_TOOL_TRANSPORT=mcp uv run uvicorn app.main:app --port 8000
```

- **身份**：工具参数带 `actor_id`，服务端按它从库里重新装配角色与权限码，再走与进程内
  完全相同的三段校验（归属 → 权限 → 参数）。传 viewer 的 id 进来照样被拒。
- **语义不重写**：服务端调 `call_tool(via="inproc")`，与进程内共用同一份 handler——
  两套实现迟早漂移成"进程内能调、MCP 调不通"。
- **降级可见**：MCP 不可用时自动降级进程内，并在结果摘要后附加"（MCP 不可用，已降级为
  进程内实现）"；成功的调用在 span 上加 `[MCP]` 前缀，编排页的部署列按实际传输标注。
- **已知边界**：MCP 端口没有 mTLS，能直连 8765 就能冒充任意 actor。生产必须加网络策略
  或 mTLS，不能靠"没人知道端口"。

## 知识问答与评估（S7）

```bash
# 评估与问答的演示种子（幂等）：2 个模型配置 + 固定 10 条用例（6 直答 / 2 改写 / 2 资料外）
# 首次升级需先跑迁移（biz_eval_run 增加 insufficient/grounded/top_k/min_score 四列）
cd backend && uv run alembic upgrade head
# 再用任意 MySQL 客户端执行 deploy/sql/04-seed-eval-chat.sql
```

- **问答**：`POST /api/v1/chat/ask`。检索命中 → 组装上下文 → 模型只依据资料作答并标 `[n]`；
  候选里最高的余弦低于 `RAG_MIN_SCORE`（默认 0.52）直接固定话术，不调模型——"没有依据时
  不生成"比"生成了再标注不确定"更可控。
- **会话记忆**：同一 `session_id` 注入最近 4 轮原文，更早轮次只注入一句摘要；新建会话清零。
  刷新不丢（消息落 `ai_chat_message`，引用随消息存 JSON）。
- **评估**：`POST /api/v1/eval/run` 串行跑用例（避开模型限流），K 与阈值随结果落库，
  换参数后的命中率不混算。同名运行自动加后缀，避免两批被汇总成一批。
- 演示语料与用例同源构造，命中率 100% 只说明链路可用，不代表开放域效果；结论里必须
  同时给出"资料外用例是否明说没资料"这一项。

## 知识库与向量化（S6）
```bash
# 默认 DashScope text-embedding-v4（1024 维），需在 .env 配 DASHSCOPE_API_KEY
# 完全离线可改 EMBEDDING_PROVIDER=local（需先 uv add sentence-transformers）
# stub 仅供 APP_ENV=test 使用，禁止用于演示与评估

# 演示语料在 data/seed/kb/，在「知识库管理」页上传即可（md/txt/pdf，≤20MB）
# 分块默认 500 字 / 100 字重叠，参数理由见 backend/app/rag/chunker.py

# 向量落在 chroma_data/（已 ignore）。换 embedding 模型必须换 CHROMA_COLLECTION
# 或清空目录重建——维度不一致时服务启动即报错，避免相似度全乱才发现。
```

## harness（规则与护栏）
- 规则入口：`CODEBUDDY.md`（唯一可信源）；本机口径：`CODEBUDDY.local.md`（不提交）
- 子代理：`.codebuddy/agents/`；技能：`.codebuddy/skills/`；校验命令：`.codebuddy/commands/harness-verify.md`
- 规范：`docs/规范/`（requirements / db_schema / api_spec / agent_spec / rag_spec）

### 钩子自测（Git Bash 执行，勿用 PowerShell）
```bash
bash .codebuddy/commands/hook-selftest.sh   # 3 条拦截 + 2 条放行，逐条断言；有失败返回非零
```
> 逐条手工命令与其余校验项见 `.codebuddy/commands/harness-verify.md`。
