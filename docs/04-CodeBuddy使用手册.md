# 04 CodeBuddy 使用手册 — 智服台 SmartDesk

> 本文件解决一件事：**把 01/02/03 三份文档"喂"进 PyCharm + CodeBuddy 的正确姿势**。
> 核心原则：文档是"资料"，按需 Read；03 的提示词是"指令"，整段复制；harness 是"规则"，只生成一次、长期生效。
> 顺序：**先建骨架（第 0 步，只做一次）→ 再按四阶段开发（每阶段按 03 的顺序发指令）**。

---

## 一、先分清三类东西，喂法完全不同

| 类型 | 具体文件 | 喂法 | 为什么 |
|---|---|---|---|
| **规则**（长期生效） | `CODEBUDDY.md`、`.codebuddy/` | 第 0 步生成到仓库根，之后**不再手动粘贴**，由 CodeBuddy 自动作为项目规则加载 | 规则每轮都占上下文，靠文件加载而不是靠你复制 |
| **资料**（按需查） | `docs/规范/requirements.md`、`db_schema.md`、`api_spec.md`、`agent_spec.md`、`rag_spec.md` | 阶段开始时**只 Read 一份**，或在会话里让它 Read 指定路径 | 一次全贴会挤爆上下文，且会诱导 AI 跨阶段乱写 |
| **指令**（每次发） | `03-提示词方案.md` 里的 P0、一~十二各段 | 打开 code block **整段复制**发到会话 | 指令要精确、可复现，不能靠转述 |

一句话记忆：**规则进文件、资料按阶段读、指令整段贴。**

---

## 二、第 0 步：把方案变成仓库骨架（只做一次）

### 2.1 先在 PyCharm 建项目

1. PyCharm → New Project → 目录名 `smartdesk`（与 01 方案 3.6 节树根一致）。
2. 在项目根建 `docs/`，把本目录下四份文件复制进去，**保留序号**：

```
smartdesk/
├─ docs/
│  ├─ 00-B2-修订题面卡片.md
│  ├─ 01-设计方案.md
│  ├─ 02-harness方案.md
│  ├─ 03-提示词方案.md
│  └─ 04-CodeBuddy使用手册.md
```

3. 打开 CodeBuddy 面板（PyCharm 右侧插件窗口），新开一个会话。

### 2.2 首条消息：让 CodeBuddy 生成 harness 实体（复制整段）

```text
你现在是 harness 工程师。请严格按 docs/02-harness方案.md 在仓库根生成 harness 实体，
不要自行增删结构，不要写业务代码。

【执行步骤】
1. 先 Read：docs/02-harness方案.md（全文）、docs/01-设计方案.md 第 3.6 节（目录树）。
2. 生成 CODEBUDDY.md：内容取 02 方案第 2 节的「CODEBUDDY.md 设计稿」原文，
   包括项目总述、技术栈、8 条硬规则、渐进披露表、阶段工作流、提交前自检清单。
   文件头加一行：> 本文件为唯一可信源，任何规则变更先改这里。
3. 生成 CODEBUDDY.local.md：只写本机口径（MySQL 口令、端口、Chroma 本地路径），
   并在 .gitignore 中排除。
4. 创建 .codebuddy/ 目录：
   - settings.json：按 02 方案注册 3 个 PreToolUse 钩子（guard_sql.py / check_desensitize.py /
     guard_agent_write.py），路径写相对仓库根。
   - hooks/ 三个脚本：按 02 方案 5.2 节的拦截目标实现，可独立 python 执行；
     入参从 stdin 读 JSON，命中拦截时 print 原因到 stderr 并 exit(2)。
   - agents/ 六个 md：orchestrator / db-designer / backend-dev / frontend-dev /
     ai-engine-dev / compliance-reviewer，各自写清职责、禁止事项、可写目录白名单。
   - skills/ 九个目录：按 02 方案第 7 节清单，每个目录一个 SKILL.md（作用+使用时机+检查项）。
   - commands/harness-verify.md：同任务复跑校验命令。
   - memory/MEMORY.md 与 memory/YYYY-MM-DD.md（今天的日期）。
5. 创建 docs/规范/ 五件套：requirements.md / db_schema.md / api_spec.md /
   agent_spec.md / rag_spec.md，内容取 02 方案第 8~12 节原文，逐份落盘。
6. 生成 .env.example（MySQL 口令占位、Chroma 路径、三家模型 key 占位、
   LangSmith 四件套：LANGSMITH_TRACING=true / LANGSMITH_ENDPOINT=https://apac.api.smith.langchain.com /
   LANGSMITH_API_KEY=占位 / LANGSMITH_PROJECT=smartdesk）与 .gitignore
   （.env、CODEBUDDY.local.md、chroma_data/、node_modules/、__pycache__/、.venv/）。
7. 不要创建 backend/ frontend/ 业务代码，不要 git commit。

【交付方式】
先输出将要创建的文件清单（路径+一句话作用），等我确认后再逐个写盘。
```

**注意两点**：一是让它先报清单再写盘（防止它一口气加戏）；二是这一步**只产骨架，不产业务代码**。

### 2.4 钩子自测的两个坑（首轮实测已踩）

- **自测在 Git Bash 跑**：PowerShell 管道给 stdin 带 BOM，钩子解析失败会静默放行——首轮实测三个拦截用例全 `exit=0`，钩子等于没装。要求 CodeBuddy 的钩子脚本按 `utf-8-sig` 读 stdin 并剥残留 BOM，然后**双向重验**：三个拦截用例必须 `exit=2`，两条合法输入必须 `exit=0`。
- **钩子用系统 Python（3.12 可跑，仅标准库）**，不要让它改成 `uv run python` 拉环境；项目代码才走 `uv python install 3.13 && uv sync`。

### 2.3 自检 harness 是否真的生效（不启动 AI 也能验）

在 PyCharm Terminal 里跑 02 方案 5.3 节那三条命令，退出码应为 `2 2 2`。三条都拦得住，说明钩子真在拦，不是摆设。

```bash
echo '{"tool_input":{"command":"mysql -e \"DROP TABLE biz_ticket\""}}' | python .codebuddy/hooks/guard_sql.py; echo "exit=$?"
echo '{"tool_input":{"file_path":"backend/app/services/ticket.py","content":"return {\"user_name\": raw_name}"}}' | python .codebuddy/hooks/check_desensitize.py; echo "exit=$?"
echo '{"tool_input":{"file_path":"backend/app/ai/agents/plan_execute_faq.py","content":"faq_propose(payload)"}}' | python .codebuddy/hooks/guard_agent_write.py; echo "exit=$?"
```

---

## 三、日常开发怎么发（每个会话都照这个套路）

### 3.1 会话开场三段式

| 顺序 | 发什么 | 说明 |
|---|---|---|
| ① | 03 的 **P0**（把「当前开发阶段」改成实际阶段） | 开立场：先挑漏洞、不替我编数字、表格输出 |
| ② | 一句**确认提示**：「按 P0 要求，先复述本阶段硬规则和要 Read 的规范文件名，等我确认再动手」 | 防止它跳过规则直接写代码 |
| ③ | 它复述对了，再发 03 里对应的**阶段指令**（如"二、脚手架与架构"） | 复述错就纠正它，别急着往下走 |

**为什么要 P0 每轮重发**：CodeBuddy 新开会话不带旧上下文，规则只靠 `CODEBUDDY.md` 加载；P0 补的是"人设与审查强度"，文件里不写这些。

### 3.2 会话怎么拆（关键，决定上下文会不会崩）

| 会话 | 内容 | 预计发几段 |
|---|---|---|
| S0 | 第 0 步 harness 实体 | 1 段 |
| S1 | 脚手架 + config + main.py | P0 → 二 |
| S2 | 数据库模型 + Alembic | P0 → 三（Read `db_schema.md`） |
| S3 | 认证鉴权 + 用户 CRUD | P0 → 四（Read `api_spec.md` 认证段） |
| S4 | 工单 CRUD + 状态流转 | P0 → 四（Read `requirements.md` + `api_spec.md` 工单段） |
| S5 | 知识库文档 CRUD + 前端三套页面 | P0 → 四 → 八 → 十六（列表/表单/详情） |
| S6 | RAG 全链路 | P0 → 五（Read `rag_spec.md`） |
| S7 | 问答评估页 | P0 → 五（第 6 条）→ 九（组件 5） |
| S8 | 5 个智能体 | P0 → 六（Read `agent_spec.md`） |
| S9 | MCP Server 两个 | P0 → 七 |
| S10 | 五个借鉴界面（模型选择/执行条/工具契约/权限矩阵/会话记忆） | P0 → 九（逐组件发，一次一个） |
| S11 | 联调与部署 | P0 → 十二 |

**一个模块一个会话**：单会话超过 15~20 轮就另开，把当前结论写进 `memory/当日日志.md` 再开新的。不要在同一个会话里连续做完前后端——上下文一长，它会开始忘规则。

### 3.3 每轮结束固定三件事

1. **让它自检**：「按 CODEBUDDY.md 提交前自检清单逐条打勾，未通过的写原因」。
2. **让它落日志**：追加 `memory/YYYY-MM-DD.md`（做了什么、改了哪些文件、遗留问题）。
3. **你本地验证**：`uv run ruff check .` → `uv run pytest -q` → 起服务点一遍页面。**验收只认你亲手点过的**（文档一要求所有功能手动验收）。

---

## 四、四阶段怎么映射（03 第 0 节的使用顺序）

| 阶段 | 会话 | 先 Read | 发 03 的哪几段 | 阶段出口（必须你亲手验） |
|---|---|---|---|---|
| 阶段一 传统业务 | S1~S5 | requirements / db_schema / api_spec（按会话各读一份） | P0 → 一 → 二 → 三 → 四 → 八 | 登录、三套 CRUD 可增删改查；状态非法跳转被拒；权限类单一线不能采纳 |
| 阶段二 RAG | S6~S7 | rag_spec | P0 → 一 → 五 → 九（组件 5） | 上传文档→分块→检索→回答带引用；删文档向量同步清；评估页跑出命中率 |
| 阶段三 Agent/MCP | S8~S9 | agent_spec | P0 → 一 → 六 → 七 | 5 个智能体各自跑通；工具契约越权被拒；写工具返回"待确认"不落库；连调 5 次停 |
| 阶段四 整合 | S10~S11 | — | P0 → 八 → 九 → 十 → 十一 → 十二 | 权限矩阵改后需重登；运行台显示模型/耗时/步数；会话记忆同窗持续、新开清零 |

阶段之间**不要跳**：阶段二要用到阶段一的工单数据，阶段三的 RAG 工具依赖阶段二的检索链路。

---

## 五、喂指令时的四个细节

1. **代码块整段复制，不改字**。03 里的约束（`uv run` 前缀、不加 Coze/Dify、`Mapped` 不写 `Column`）都是防错项，改一句它就敢走偏。
2. **贴代码而不是描述代码**。让它改已有模块时，把 `models/base.py`、`core/deps.py`、`permissions.py` 一起贴进去，否则它会重复造一份 `get_db`。
3. **一次只要一个交付物**。别发"把工单模块前后端一起做了"——它会给半成品；拆成"先 schemas+repository+service，我确认后再 router"。
4. **它自作主张时，用规则回压**，不要说"我觉得不太好"。原话：`这违反 CODEBUDDY.md 硬规则第 N 条 / 01 方案 3.6 节目的录树不允许新增目录，请回退并说明为什么加。`

---

## 六、交付前（对应文档一/二的验收）

| 动作 | 做法 |
|---|---|
| harness md 一起提交 | 提交 `CODEBUDDY.md` + `docs/规范/*.md` + `docs/0X-*.md`；`CODEBUDDY.local.md` 与 `.env` 不进 git |
| 面试压测 | 把 01 设计方案 8 节贴给 CodeBuddy，发文档四 P9 的 15 问，让它扮演面试官；答不上的题回补，**至少跑三轮** |
| 验收记录 | 每个阶段出口的手动验收截图/记录放 `docs/验收记录/`，这是文档一"四阶段迭代"的实证 |

---

## 七、五个常见坑

| 坑 | 后果 | 正确做法 |
|---|---|---|
| 一上来把 01/02/03 全文贴进会话 | 上下文被资料占满，写到第三个文件就开始忘规则 | 资料放 `docs/`，让它 Read 指定文件 |
| 没做第 0 步就直接让写业务代码 | 三份方案形同废纸，钩子不生效，红线全靠它自觉 | 第 0 步先做，钩子自测通过再开工 |
| 在会话里临时改口径（比如换库、加页面） | 规则文件与代码分叉，越写越乱 | 先改 `CODEBUDDY.md`，再让它在同一轮按新规则回改 |
| 一个会话从头做到尾 | 后期回答质量断崖下降，重复造轮子 | 一模块一会话，结论落 `memory/` 再开新的 |
| 只让它写、不自己点 | 演示时点不通，验收时说不出哪一步写库 | 每阶段按 01 的 90 秒演示路径亲手走一遍 |
| LangSmith 只配 key 不配 endpoint | APAC 的 key 被美国端点判无效，trace 一条都传不上去，且报错不提示原因 | `.env` 必须有 `LANGSMITH_ENDPOINT=https://apac.api.smith.langchain.com`；key 要在 apac 区 UI 生成 |
| 演示当场跑完就点"查看步骤" | trace 异步上报，链接先打开是空的，场面尴尬 | 演示前先跑一次预热；或提前录屏兜底 |
