# 智服台 SmartDesk · IT 服务台智能体平台

## 项目目标
面向 IT 服务台场景的智能体平台：工单智能分派、二线有效性回填、FAQ 候选治理、RAG 知识问答与评估，
并提供 5 个智能体（ReAct / Plan & Execute / Router + Skill / RAG / LangGraph）与模型服务管理。

### 专业组何时确定（工单分派模型）

专业组不是报单时填的，而是**一线在分派台定组**，这样 AI 建议才有真正的决策空间：

| 阶段 | 谁 | 专业组 | 说明 |
| --- | --- | --- | --- |
| 报单 / 批量导入 | 报单人 | `unassigned`（待定组） | 只写标题、描述、园区；权限类按文本关键词预判标记，不看组 |
| 生成建议 | 一线 | 不变 | 关键词规则（rules-v1）给出建议组 + 置信度 + 历史方案，仅参考 |
| 采纳分派 | 一线 | **写入真实组** | `adopt()` 是唯一的定组入口，必须显式选组；权限类强制落「账号权限」组并转二线 |
| 处理 / 验收 / 闭环 | 二线 / 报单人 | 已定，不再变 | 二线按组接单，按组过滤、跨组拦截、同源归并以最终组为准 |

未定组单不参与同源归并（否则全部 `unassigned` 会被凑成一批），定组后的下一轮扫描才会纳入。
分派建议当前是关键词规则基线（A），设计文档的 B/C 基线（向量 / 混合检索 + 重排）尚未接入。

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

# 4. 种子数据：6 个内置角色 + 22 个权限码 + 权限矩阵 + 6 类字典 + 演示账号
#    （幂等，可重复执行；只重置角色矩阵，不会覆盖已改过的账号密码）
mysql -uroot -p smartdesk < deploy/sql/03-seed-rbac.sql
```
> 演示账号：`admin / Admin@123`（种子值）、`supervisor|frontline|secondline|viewer|reporter / Smart@123`。
> 报修员用 `reporter / reporter02 / reporter03` 登录「报修验收台」提单与验收；管理员同样可在验收台代验任意单（留审计）。
> 注意：本机演示环境里 admin 的密码在开发过程中已改成 `Admin@123`，重跑 03 脚本不会覆盖它
> （`INSERT IGNORE` 语义）；新建库则仍是 `Admin@123`，以首次登录的实际值为准。
> 仅限本地演示，共享环境部署前必须改密（登录页的"演示账号"快捷入口同步删除）。
> 迁移脚本在 `backend/alembic/versions/`，连接串由 `alembic/env.py` 从 `.env` 注入，
> `alembic.ini` 里的 `sqlalchemy.url` 必须留空（口令不进仓库）。
> 新增/改表流程：改 `app/models/` → `uv run alembic revision --autogenerate -m "说明"` →
> 人工检查生成的脚本 → `upgrade head`。禁止直接手改数据库。

## 启动步骤

```bash
# 一次性：环境变量（仓库根）
cp .env.example .env      # 填入本机 MySQL 口令、模型 key、LangSmith key

# 一条命令启动全部（清端口 → MCP 8765 → 后端 8000 → 前端 5173 → 健康检查）
.\start.cmd
```

`start.cmd` 是 `start.ps1` 的包装（带 `-ExecutionPolicy Bypass`，双击也能跑）。
三个服务各自写到一个 `logs\run-*.bat`，再用隐藏窗口执行，所以日志在
`logs\{mcp,api,web}.{out,err}.log`，正常关掉终端也不影响它们。

启动后若很快又变成"未运行"：先 `.\start.cmd -Status` 看状态，再看 `logs\*.err.log`。
最常见的原因是端口被别的程序占着（脚本会直接报进程名，不会替你杀）。

| 命令 | 作用 |
| --- | --- |
| `.\start.cmd` | 重启全部：先结束占用 8000/8765/5173 的进程，再启动 |
| `.\start.cmd -Stop` | 全部停止（含不占端口的残留 node/python） |
| `.\start.cmd -Status` | 只看谁在跑，不动进程 |

只杀 `python` / `pythonw` / `node` 三类进程；端口若被别的程序占着，脚本报出进程名并退出，
不替你判断"这端口能不能杀"。前端用 `--strictPort` 启动：5173 被占就让 vite 直接失败，
免得它悄悄换到 5174 而健康检查查的是别的进程。

### 同时登录多个账号（多开演示）

演示工单流转时要同时看报单人、一线、二线三个视角，但一个浏览器标签页只放得下一个登录态：
token 存 `localStorage`，而同源（`127.0.0.1:5173`）的所有标签页共用一份 `localStorage`，
第二个标签登录会覆盖第一个，并靠 `storage` 事件把别的标签一起改掉。

做法是给每个标签页一个独立的**登录位**（`sessionStorage` 记录，token 的 key 加 `#b` 这类后缀）：

- 登录后点右上角头像 → **新开独立登录位（多账号演示）**，新标签页自带一个空闲登录位；
- 也可以直接在地址栏加参数，如 `http://127.0.0.1:5173/?profile=c`，参数读入后会自动从地址里抹掉；
- 非默认登录位的标签页，右上角会显示 `登录位 B` 这样的标记，方便演示时确认自己在哪个账号下；
- 每个登录位各存一份 token，互不覆盖、互不同步；关掉标签页即释放，默认登录位行为与单账号时完全一致。

同一登录位的多个标签页仍然是共享的（这是有意的：同一账号在不同标签里看到的状态要一致）。

### 环境自检与本地数据

换机器或接手环境时先自检，别靠"重启试试"：

```bash
cd backend
uv run python -m scripts.check_env             # 全量：配置/MySQL/迁移/表/向量索引/embedding/LLM/图检索/数据量
uv run python -m scripts.check_env --offline   # 无网或不想花 token，只查本地
uv run python -m scripts.check_env --json      # 机器可读；退出码 0 = 环境可用
```

每项都给结论 + 修复方向（迁移落后会直接提示 `uv run alembic upgrade head`），
最后一行是总判断。向量索引与库内片段数不一致时会告警，提醒重建索引而不是让你去猜召回为什么变差。

联调数据一条命令摆好（四步各自幂等，重复执行不会造重复数据）：

```bash
cd backend
uv run python -m scripts.seed_dev_data              # 历史工单 + 处理人纠偏 + FAQ 指引 + 待复核候选
uv run python -m scripts.seed_dev_data --skip-api   # 后端没起时只跑库内两步
```

后两步要登录走接口，因此要求后端已在 8000 运行；探测不到就跳过并提示，不中断前两步。

### 手工启动（调试单个服务时）

```bash
# 后端（工作目录 backend/）
uv run uvicorn app.main:app --reload --port 8000
# 文档：http://127.0.0.1:8000/docs

# 前端（工作目录 frontend/）
npm run dev

# MCP 工具服务（工具走协议时才需要单独起；改了 tools.py 必须重启它）
cd backend && uv run python -m app.mcp.server --port 8765

# 测试与静态检查（工作目录 backend/）
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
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
  span 命名：`agent:<id>`（根）→ `skill:<架构/能力>` → `llm:<用途>` / `tool:<name>`，
  LangGraph 节点名即步骤名；嵌套 span 在 trace 里是真父子关系，不是压平的一层。
  未配 `LANGSMITH_API_KEY` 时 `run_id` 为空、页面显示"未接入"，不生成假 id。

- **模型服务**：`/api/v1/models` 增删改查 + 设默认 + 连通性测试。密钥只存**环境变量名**
  （`api_key_env`），运行时从 `.env` 取；默认模型全局唯一由 Service 保证，默认模型与
  被智能体引用的模型不可删。测试按真实调用路径打一次最小请求，测出来的"可用"才等于"能用"。
- **权限**：`agent:run`（跑与看记录，一线也有）、`agent:manage`（改启停与提示词）、
  `model:manage`（模型配置与测试，测试接口也挂它，避免变成任意 URL 探测口）。

## LangSmith 接入（APAC）

```bash
cd backend && uv run python -m app.cli.langsmith_check          # 自检：真发一条 trace 并回读
cd backend && uv run python -m app.cli.langsmith_check --dry-run # 只看配置，不发请求
```

自检分四段，每段给出可执行结论：配置齐全 → 能写入 → 能回读（含 project_id）→ 链接能拼。
出问题直接指向原因，不用去猜"为什么页面上有个 run 却点不开"。

- **端点必须显式传**：`.env` 由 pydantic-settings 解析进 `settings`，**不写回 `os.environ`**，
  而 SDK 只认环境变量——只填 key 的话它会退回默认的美国端点，APAC 的 key 打过去 401。
  所以 `get_client()` 显式构造 `Client(api_url=settings.langsmith_endpoint, ...)`。
- **收尾用 `update_run`，不是再 `post()` 一次**：`post()` 走 `create_run`，同一个 run id
  创建两次时服务端不保证补上 `end_time`，实测约一半 trace 根节点永远 `pending`（子 span
  全绿、根节点灰着）。`update_run` 是"结束一个已存在的 run"的官方入口，实测稳定。
  这两条都有回归测试钉着（`tests/test_agent_tools.py::TestTrace`）。
- **链接靠两段 uuid**：`/o/<org-id>/projects/p/<project-id>/r/<run-id>`。项目首次上报时
  自动创建，`project-id` 从自检输出里抄，填进 `LANGSMITH_PROJECT_ID` 即可。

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
- **已知局限（S11 已量化，结论是否定性的）**：语料扩到 32 篇 / 99 个片段、37 条用例后，
  三种方式的命中率是 `vector` 37/37、`hybrid` 36/37、`hybrid_rerank` 37/37，首位命中**同为
  29/31 = 93.5%**——混合检索在本语料上**没有可测收益**，连错误码组（BM25 的设计目标场景）
  也是 5/5 全过。可见差异只有三处：#20 靠字面匹配修好首位命中、#24 因 RRF 只按名次融合
  被 BM25 噪声挤掉过阈值片段（重排可修回）、#8/#14 属文档层面歧义。逐条分析、复现命令与
  为什么不调参凑数，见 [`docs/05-检索评估与语料规模.md`](docs/05-检索评估与语料规模.md)。
  默认仍用 `hybrid_rerank` 的依据不是"更好"，而是**融合与重排成对使用**时不会出现 #24
  那种退化；单用 `hybrid` 是半成品。

## 语料扩容与评估收口（S11）

```bash
# 1) 语料：32 篇 / 99 个片段（24 篇新 IT 主题 + 4 篇主题相邻的干扰文档）
cd backend && uv run python -m app.cli.seed_kb          # 幂等；--replace 重建同篇
# 2) 用例：37 条（直答 15 / 改写 2 / 难例 9 / 错误码 5 / 资料外 6）
mysql -uroot -p smartdesk < deploy/sql/07-seed-eval-corpus-expand.sql   # 回填 expected_doc + 16 条
mysql -uroot -p smartdesk < deploy/sql/08-seed-eval-code-cases.sql      # 错误码组 5 条
# 3) 三批对比运行（评估页「运行记录 → 对比选中」，或 POST /eval/run 指定 retrieval_mode）
#    s11b-vector / s11b-hybrid / s11b-rerank 已在库里，可直接对比
```

- **为什么要扩语料**：4 篇 20 个片段时候选池比 `top_k` 还小，三种方式都是满分，指标无法
  回答任何问题。扩容后 37 条用例的结论是"混合检索没有可测收益"，逐条分析见 `docs/05`。
- **种子导入必须可复现**：`app/cli/seed_kb.py` 走的是与页面上传完全相同的
  `KbService.upload`（解析 → 分块 → 向量化 → 失效 BM25 指纹），不是直写表；
  否则"命令灌的数据"和"用户点的数据"会不一致，评估就失去可比性。
- **首位命中要有分母**：`expected_doc` 不填的用例不进首位命中统计（显示"—"而不是 0%）。
  阶段二后补的预期文档已在 `07` 里一次补齐，资料外的 6 条故意留空。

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
- **会话记忆**：**同一 `session_id` 内持续记忆**——问过的问答全部注入，一直追问就一直记得，
  新建会话才清零；长度只做兜底（`MEMORY_MAX_CHARS` 默认 1.6 万字符 ≈ 30 轮），超了从最早处截断
  并折成一句"此前还讨论过…"。刷新不丢（消息落 `ai_chat_message`，引用随消息存 JSON）。
- **会话状态提问**：`上一个问题是什么` / `我问过哪些问题` / `你上一个回答是什么` 不检索、不调模型，
  直接按历史作答（`app/rag/conversation.py`）——这类答案不在知识库里，走 RAG 必然答错。
- **评估**：`POST /api/v1/eval/run` 串行跑用例（避开模型限流），K 与阈值随结果落库，
  换参数后的命中率不混算。同名运行自动加后缀，避免两批被汇总成一批。
- 演示语料与用例同源构造，命中率 100% 只说明链路可用，不代表开放域效果；结论里必须
  同时给出"资料外用例是否明说没资料"这一项。

## 知识库与向量化（S6）
```bash
# 默认 DashScope text-embedding-v4（1024 维），需在 .env 配 DASHSCOPE_API_KEY
# 完全离线可改 EMBEDDING_PROVIDER=local（需先 uv add sentence-transformers）
# stub 仅供 APP_ENV=test 使用，禁止用于演示与评估

# 演示语料在 data/seed/kb/（32 篇 / 99 个片段，含 4 篇主题相邻的干扰文档）
# 一条命令灌库（幂等：同名已存在则跳过；改了文档内容用 --replace）
cd backend && uv run python -m app.cli.seed_kb
#   --dir 指定目录 / --only 关键字 只重建某几篇 / --dry-run 只看计划
# 也可以仍在「知识库管理」页逐篇上传（md/txt/pdf，≤20MB），两条路径都走同一套解析分块
# 分块默认 500 字 / 100 字重叠，参数理由见 backend/app/rag/chunker.py

# 向量落在 chroma_data/（已 ignore）。换 embedding 模型必须换 CHROMA_COLLECTION
# 或清空目录重建——维度不一致时服务启动即报错，避免相似度全乱才发现。
```

## harness（规则与护栏）
- 规则入口：`CODEBUDDY.md`（唯一可信源）；本机口径：`CODEBUDDY.local.md`（不提交）
- 子代理：`.codebuddy/agents/`；技能：`.codebuddy/skills/`；校验命令：`.codebuddy/commands/harness-verify.md`
- 规范：`docs/规范/`（requirements / db_schema / api_spec / agent_spec / rag_spec）
- 分支与发布：`docs/09-分支与发布规范.md`（Git Flow：feature → develop → release → master，
  受保护分支走 PR，合并策略与版本约定见文档；变更记录见 `CHANGELOG.md`）
- 远程仓库：https://gitee.com/bianxinchen/smart_desk （`master` 对应 tag `v1.0.0`）

### 钩子自测（Git Bash 执行，勿用 PowerShell）
```bash
bash .codebuddy/commands/hook-selftest.sh   # 3 条拦截 + 2 条放行，逐条断言；有失败返回非零
```
> 逐条手工命令与其余校验项见 `.codebuddy/commands/harness-verify.md`。
