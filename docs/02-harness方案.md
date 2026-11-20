# 02 Harness 方案 — 智服台 SmartDesk

> 范本：`medical_registration` 教学骨架（六大组件），全盘继承其结构与硬度口径，并做本项目三处增量。
> **本轮只出方案、不落实体**；开发时按本方案在仓库根生成 harness 实体——按所用助手**二选一**：CodeBuddy 开发生成 `CODEBUDDY.md` + `.codebuddy/`，WorkBuddy 开发生成 `WORKBUDDY.md` + `.workbuddy/`，**两套不同时存在**。
> 文档二要求："完全按照 harness 工程的思路完成项目""提交项目源代码和 harness 的相关 md 文件"——本方案即交付口径。

---

## 1. 总体结构

### 1.1 形态选择（二选一，不共存）

按当前开发所用的 AI 助手选定**一种**形态，只存在一套 harness 目录：

| 你用什么开发 | 仓库里生成的 harness | 说明 |
|---|---|---|
| PyCharm + CodeBuddy 插件 | `CODEBUDDY.md` + `.codebuddy/` | 主形态（文档三口径），随仓库提交 |
| WorkBuddy 会话 | `WORKBUDDY.md` + `.workbuddy/` | 结构与主形态逐文件等价：规则入口、agents、hooks、skills、commands、memory 一一对应 |

**同源等价规则**：无论哪种形态，六大组件的内容口径完全一致（同一份设计稿落盘到不同的入口文件名与目录名下）。切换开发工具时，按另一形态重新生成即可，旧形态目录删除或保留其一，**禁止两套同时存在**。

### 1.2 规则分层（继承医疗版）

- 用户级 `~/.codebuddy/CODEBUDDY.md`：个人习惯（uv、Python 3.13、本机路径）
- 项目级 `CODEBUDDY.md`：团队规范，**提交 git**
- 本地覆盖 `CODEBUDDY.local.md`：本机临时口径（MySQL 口令、端口等），**不提交**

### 1.3 harness 目录规划（后续生成）

```
smartdesk/
├─ CODEBUDDY.md                          # 唯一可信源（设计稿见第 2 节）
├─ CODEBUDDY.local.md                    # 本机覆盖（含 MySQL 口令），不提交
└─ .codebuddy/
   ├─ settings.json                      # permissions + PreToolUse 钩子注册
   ├─ hooks/
   │  ├─ guard_sql.py                    # 拦高危 SQL（DROP/ALTER/TRUNCATE）
   │  ├─ check_desensitize.py            # 拦工单/用户敏感字段明文出参
   │  └─ guard_agent_write.py            # 拦未带人工确认标记的工具写调用（本项目新增）
   ├─ agents/                            # 6 个窄角色子代理（第 3 节）
   │  ├─ orchestrator.md  db-designer.md  backend-dev.md
   │  ├─ frontend-dev.md  ai-engine-dev.md  compliance-reviewer.md
   ├─ skills/                            # 一技能一目录（第 7 节）
   ├─ commands/harness-verify.md         # 同任务复跑校验命令
   └─ memory/
      ├─ MEMORY.md                       # 项目长期记忆（团队约定文件日志）
      └─ 2026-XX-XX.md                   # 日期日志，append-only
```

### 1.4 文档同步规则（源 → 镜像）

- **唯一可信源**：`E:\ai\项目制作\项目3\项目三V2\`（00~04 五份方案）。方案只在该目录维护。
- 仓库 `docs/` 是**镜像，只读不改**：方案更新后整份覆盖，禁止在仓库侧手改（否则下次同步即丢改动）。
- 同步后按「文件 / 行数 / 修改时间」三列核对，任一项不一致即视为未同步。
- 仓库侧发现方案内容缺失（如查不到 §5.4）时，正确动作是**报告差异、等待覆盖同步**，禁止"按理解补写"——补写会让镜像变成第二可信源，此后无法判断谁对。

## 2. 组件一：上下文工程 — `CODEBUDDY.md` 设计稿

> 生成实体时按以下内容落盘（篇幅按需裁剪占位说明，硬规则与披露表必须全量）。

```markdown
# CODEBUDDY.md — 智服台 SmartDesk Harness 唯一可信源

## 项目总述
- 名称：智服台 SmartDesk · IT 服务台智能体平台（FastAPI + Vue3 前后端分离）
- 技术栈：Vue3 + TypeScript + Element Plus / FastAPI + SQLAlchemy 2.0 + Pydantic v2 / MySQL 8 / Chroma / LangChain + LangGraph / MCP
- 环境：Python 3.13.x，uv 管理，命令一律 `uv run` / `uv add` 前缀
- 业务：工单分派（智能推荐/采纳改派/批量合并）、二线有效性回填、FAQ 候选与版本、RAG 知识问答与评估、5 个智能体（ReAct / Plan&Execute / Router+Skill / RAG / LangGraph）、模型服务管理、RBAC 权限矩阵

## 全局硬性规则（不可豁免）
1. 不得自动执行任何账号或权限变更；工单状态变更与 FAQ 生效必须经人工确认接口，Agent 只产出候选
2. 智能体工具写操作（faq_propose 等）必须携带人工确认标记，未确认调用会被 guard_agent_write 拦截
3. 工单标题、处理备注中出现的员工姓名/工号出参必须脱敏（desensitize.py），禁止明文输出与硬编码
4. 数据库变更先输出 SQL 脚本；DROP / ALTER / TRUNCATE 必须人工确认（guard_sql 拦截）
5. 接口 RESTful，统一返回 {code, msg, data}，入参出参一律 Pydantic V2
6. 权限校验以权限矩阵为准（模块.动作权限码），Agent 工具契约复用同一套权限码，禁止绕过
7. 分层禁止跨层调用：Router→Service→Repository→Model；Agent 与 RAG 代码只写在 app/ai/ 与 mcp-servers/
8. 不集成 Coze/Dify（项目规定）；模型路由仅限：本地 Ollama / DashScope / DeepSeek

## 渐进披露（按阶段 Read，勿一次全灌）
| 阶段 | 只加载 |
| - | - |
| 需求澄清 | docs/规范/requirements.md |
| 数据库设计 | docs/规范/db_schema.md、lint-sql-risk |
| 接口开发 | docs/规范/api_spec.md、fastapi-rest-router、api-response-wrapper |
| RAG 开发 | docs/规范/rag_spec.md、rag-chunk-retrieval |
| Agent/MCP 开发 | docs/规范/agent_spec.md、mcp-tool-contract、agent-react-loop |
| 前端页面 | docs/规范/requirements.md、vue-page-list-form、data-desensitize |
| 交付验收 | 本文件、.codebuddy/memory/MEMORY.md |

## 子代理分工（.codebuddy/agents/）
| 角色 | 定义文件 | 权限边界 |
| - | - | - |
| 主调度 | 当前会话 | 拆解、并行委派、汇总、写记忆；不直接写业务代码 |
| 数据库设计 | db-designer.md | tools: Read, Grep, Glob；只输出 SQL 草案 |
| 后端 FastAPI | backend-dev.md | 可写，仅 backend/app/（ai/ 除外） |
| 前端 Vue3 | frontend-dev.md | 可写，仅 frontend/src/ |
| AI 引擎 | ai-engine-dev.md | 可写，仅 backend/app/ai/ 与 mcp-servers/ |
| 代码合规 | compliance-reviewer.md | tools: Read, Grep, Glob；只出问题清单不改代码 |

## 调度策略
- 无依赖任务同轮并行委派；前端/后端/AI 引擎/校验互不共享上下文
- 高危操作（SQL 变更、批量删除、密钥写入）切计划模式人工确认
- PreToolUse 钩子优先级高于本文件任何文字规则
- 每轮完成后进度追加到 .codebuddy/memory/YYYY-MM-DD.md，不覆写
```

## 3. 组件二：Agent 专业化（6 个子代理）

继承医疗版 4 角色 + 新增 1 个，要点：

| 角色 | 关键约束 |
|---|---|
| `orchestrator.md` | 只拆解委派汇总写记忆，不写业务代码 |
| `db-designer.md` | 只读；SQL 草案须经人工确认 |
| `backend-dev.md` | 仅 backend/app/（不含 ai/）；遵守响应结构与分层 |
| `frontend-dev.md` | 仅 frontend/src/；遵守统一响应剥壳约定 |
| `ai-engine-dev.md`（**新增**） | 仅 backend/app/ai/ 与 mcp-servers/；Agent 必须继承 AgentBase（≤5 次工具、失败终止、执行记录）；RAG 改动必须同步 rag_spec；工具必须注册进 contract.py，禁止裸调 handler |
| `compliance-reviewer.md` | 只读；按硬规则 8 条 + 红线表出 P0~P3 问题清单 |

> 硬度口径：子代理靠 `tools` 白名单 + `settings.json.permissions.deny` 做**配置级**隔离；真正不可绕过的拦截由 PreToolUse 钩子兜底。

## 4. 组件三：持久化记忆

- `.codebuddy/memory/MEMORY.md`：项目长期记忆（表结构决议、口径决议、踩坑结论），≤3000 字符，原地更新
- `.codebuddy/memory/YYYY-MM-DD.md`：日期日志，**append-only**，记录每轮完成内容与遗留问题
- 记忆内容必须可追溯："为什么这么定" 一句话必须保留（防 AI 编数字）

## 5. 组件四：架构护栏

### 5.1 `settings.json` permissions 草案（软层）

```json
{
  "permissions": {
    "deny": [
      "Bash(mysql*)", "Bash(*DROP*)", "Bash(*TRUNCATE*)",
      "Write(**/.env)", "Write(**/chroma_data/**)"
    ]
  },
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash", "command": "python .codebuddy/hooks/guard_sql.py" },
      { "matcher": "Write|Edit", "command": "python .codebuddy/hooks/check_desensitize.py" },
      { "matcher": "Bash|Write", "command": "python .codebuddy/hooks/guard_agent_write.py" }
    ]
  }
}
```

### 5.2 三个钩子（硬层，退出码 2 = 拦截）

| 钩子 | 拦截内容 | 本项目特化 |
|---|---|---|
| `guard_sql.py` | DROP/ALTER/TRUNCATE、`mysql -e` 直执行 | 沿用医疗版 |
| `check_desensitize.py` | 出参代码中出现未脱敏员工姓名/手机号模式 | 从"患者身份证"改为"工单文本中的员工姓名/工号" |
| `guard_agent_write.py`（**新增**） | 调用 `faq_propose` 等写工具的代码/命令缺 `"confirm": false→true 由人工接口写入` 标记；对 `biz_ticket.status`、`biz_faq_version` 的直接 UPDATE | 兑现 B2 红线"写操作必须人工确认"，也是 A-06 执行边界的工程实证 |

### 5.3 钩子自测（不启动 CodeBuddy 也能验）

```bash
echo '{"tool_input":{"command":"mysql -e \"DROP TABLE biz_ticket\""}}' | python .codebuddy/hooks/guard_sql.py; echo "exit=$?"
echo '{"tool_input":{"file_path":"backend/app/services/ticket.py","content":"return {\"user_name\": raw_name}"}}' | python .codebuddy/hooks/check_desensitize.py; echo "exit=$?"
echo '{"tool_input":{"file_path":"backend/app/ai/agents/plan_execute_faq.py","content":"faq_propose(payload)"}}' | python .codebuddy/hooks/guard_agent_write.py; echo "exit=$?"
```

预期退出码依次：`2`、`2`、`2`（缺确认标记被拦）。

**自测必须双向**：拦截用例之外，再各跑一条合法输入确认 `exit=0`（如 `uv run pytest -q` 过 guard_sql、已脱敏出参过 check_desensitize）——只验拦截不验放行，修 bug 时容易修成"见什么拦什么"。

**自测环境两条铁律**（首轮实测踩过的坑）：
1. **在 Git Bash 跑，不要在 PowerShell 跑**：PowerShell 5.1 管道往原生进程 stdin 写内容带 BOM（`\ufeff`），钩子 JSON 解析失败会静默放行（首轮三用例全 `exit=0`，钩子形同虚设）。钩子脚本一律按 `utf-8-sig` 读 stdin 并剥离残留 BOM；CodeBuddy 实际调用传的是干净 JSON，此坑只影响手工自测。
2. **钩子用系统 Python 跑即可（仅标准库）**，不要求 3.13，也不许改成 `uv run python` 方式——每次工具调用都拉 uv 环境解析，延迟大，且钩子必须独立于项目环境（项目环境挂了钩子还得能拦）。项目代码本身才要求 `uv python install 3.13 && uv sync`。
3. **自测脚本必须进仓库**（`.codebuddy/commands/hook-selftest.sh` 或 `scripts/`），不许留在系统 TEMP：换机器、换协作人都要能一条命令复跑。

### 5.4 钩子维护红线（独立小节，不占用 8 条硬规则编号）

1. 改钩子必须双向自测：拦截用例 `exit=2`，合法用例 `exit=0`，正反各≥2 条，改动后全部重跑。
2. 自测在 Git Bash 跑；PowerShell 仅辅助，其管道 BOM 会让结果失真。
3. 解析失败禁止静默 `exit 0`：必须 stderr 留痕（`hook 输入解析失败：<原因>`），否则钩子失效无人知晓。
4. 钩子只依赖标准库 + 系统 Python，不引入项目依赖，不走 `uv run`。

## 6. 组件五：反馈循环

- 校验发现问题 → 先写/更新对应 Skill → 复跑同一任务（`commands/harness-verify.md`：读取当日日志中最后一条任务，按其验收口径重跑并输出通过/未通过清单）
- 每轮日志追加；同一问题第二次出现必须升级为技能或硬规则，不允许口头提醒

## 7. 组件六：熵管理（skills 清单，一技能一目录）

| 技能 | 作用 | 来源 |
|---|---|---|
| `fastapi-rest-router` | Router 分层与状态码规范 | 继承医疗版改造 |
| `api-response-wrapper` | {code,msg,data} 封装与全局异常 | 继承 |
| `mysql-create-table` | 建表脚本要点（索引/约束/软删除） | 继承（PG→MySQL） |
| `lint-sql-risk` | SQL 风险清单 | 继承 |
| `vue-page-list-form` | 列表/表单/详情页模板规范 | 继承 vue-booking-form 改造 |
| `data-desensitize` | 脱敏规则与实现位置 | 继承改造 |
| `rag-chunk-retrieval` | 分块/混合检索/重排参数与评估口径（对齐 rag_spec） | **新增** |
| `mcp-tool-contract` | 工具契约三段校验 + MCP Server 编写规范（对齐 agent_spec） | **新增** |
| `agent-react-loop` | AgentBase 行为约束（次数/失败/反问/记录） | **新增** |
| `hook-selftest` | 钩子双向自测口径：正反各≥2 条、改动后全部重跑、Git Bash 跑、解析失败留痕、系统 Python 直跑 | **新增（首轮实测缺口，2026-11-13）** |

技能评审：每阶段末标注「在用 / 合并 / 下线」。技能清单是基线不是上限——由真实故障催生的技能必须建，建了就要在阶段末接受"保留/合并/下线"评审。

## 8. 规范一：requirements.md（业务需求）

```markdown
# requirements.md — 智服台业务需求
> 渐进披露：只在「需求澄清 / 前端页面」阶段 Read。

## 核心实体
1. 用户 sys_user：id、用户名、姓名、密码哈希、角色、所属园区、状态
2. 工单 biz_ticket：id、编号（业务侧生成，TS-前缀）、标题、描述、提单人、
   专业组（5 组枚举）、状态（待分派/已分派/处理中/已回复/待复核/已关闭）、
   是否权限类、批次 id、创建/更新时间
3. 工单事件 biz_ticket_event：id、工单 id、动作（推荐/采纳/改派/回填/关闭）、
   操作人、摘要、创建时间（append-only）
3.1 工单批次 biz_ticket_batch：批次号、归并指纹、专业组/园区、时间窗起止、工单数、
   确认状态（待确认/已确认/已忽略）、确认人与确认时间（同源批量合并的落点）
4. FAQ 候选 biz_faq_candidate / FAQ 版本 biz_faq_version：候选含标题、内容、
   来源事件 ids、状态（待复核/已生效/已驳回）；版本含版本号、生效时间、内容快照
5. 知识库文档 rag_document / rag_chunk：文档名、格式、状态、chunk 文本与位置
6. 评估用例 biz_eval_case / biz_eval_run：问题、预期检索、最低来源要求、启用状态

## 核心功能
1. 登录、注册（或管理员添加用户）
2. 用户 / 工单 / 知识库文档三套 CRUD（分页 + 至少一种业务筛选）
3. 工单分派台：智能推荐、采纳/改派、按历史方案回复、同源批量合并确认
4. 二线复核：有效性回填（无效须标原因）
5. FAQ 候选复核生效与版本对比
6. 知识问答（引用可溯源）、问答评估用例运行
7. 5 个智能体（见 agent_spec）与模型服务管理

## 业务约束
- 工单编号唯一；状态只能按「待分派→已分派→处理中→已回复→待复核→已关闭」单向流转
- 权限类工单（账号/权限）强制转二线，一线不可采纳自动推荐结果
- FAQ 候选未复核不得生效；版本号只增不减
- 会话记忆：同一会话持续，新建会话重置

## 红线
- 不得自动执行账号/权限变更；不得自动判定已解决；不得自动发布 FAQ
- 员工姓名/工号出参必须脱敏
```

## 9. 规范二：db_schema.md（数据库设计）

```markdown
# db_schema.md — 智服台数据库设计（MySQL 8）
> 渐进披露：只在「数据库设计」阶段 Read。建表先出 SQL 脚本人工确认；
> DROP/ALTER/TRUNCATE 被 guard_sql.py 拦截。

- 数据库名：smartdesk；字符集 utf8mb4；引擎 InnoDB
- 连接：mysql+pymysql://root:****@localhost:3306/smartdesk（真实口令在 .env，不入库）

## 表清单（4 组 19 张）
| 组 | 表 |
| - | - |
| 系统 | sys_user, sys_role, sys_permission, sys_role_permission, sys_dict, sys_op_log |
| 业务 | biz_ticket, biz_ticket_event, biz_ticket_batch, biz_faq_candidate, biz_faq_version, biz_eval_case, biz_eval_run |
| AI | ai_chat_session, ai_chat_message, ai_exec_record, ai_model_config |
| RAG | rag_document, rag_chunk |

## 通用字段约定
id BIGINT PK AUTO_INCREMENT；create_at DATETIME DEFAULT CURRENT_TIMESTAMP；
update_at DATETIME ... ON UPDATE CURRENT_TIMESTAMP；is_deleted TINYINT DEFAULT 0
（biz_ticket_event 与 ai_exec_record 除外：只增不改，无软删除）

## 关键约束
- biz_ticket.ticket_no 唯一索引；编号业务侧生成（TS-yyyymmdd-序号）
- biz_ticket.status 状态流转单向，由 Service 层校验，DB 层 CHECK 兜底
- biz_ticket_batch：批次号唯一（BT-yyyymmdd-序号），记录归并指纹(source_sig)/组/园区/时间窗/
  工单数/确认状态(candidate→confirmed|dismissed)/确认人；biz_ticket.batch_id 指向本表，
  合并不自动生效，必须一线确认后状态才变 confirmed（人工确认点）
- biz_faq_version.version_no 与 doc_key 联合唯一，只增不减
- biz_eval_run.case_id 外联 biz_eval_case；记录命中片段数/引用/人工判定
- ai_exec_record：agent_id、session_id、model、cost_ms、tool_calls、steps、result_status、langsmith_run_id（可空；在线时由 tracer 回写，供运行台跳转 LangSmith 看完整决策步骤）
- rag_chunk：document_id + chunk_index 联合唯一；存文本/位置；向量本体在 Chroma（collection 名 = 文档表联动），删除文档必须同步删向量
- 不自动加外键，由人工评估；扣减/回退类操作必须事务内完成
```

## 10. 规范三：api_spec.md（接口规范）

```markdown
# api_spec.md — 后端接口规范
> 渐进披露：只在「接口开发」阶段 Read。

- 基础前缀 /api/v1；认证 Bearer JWT（access 30min / refresh 7d）
- 统一返回 {code:int, msg:str, data:any}；200 成功 / 400 参数 / 401 未登录 / 403 无权限 / 404 不存在 / 500 内部异常

## 接口清单（核心）
| 方法 | 路径 | 说明 |
| - | - | - |
| POST | /api/v1/auth/register / login / refresh | 注册、登录、刷新 |
| CRUD | /api/v1/users, /users/{id} | 用户管理（分页/筛选） |
| CRUD | /api/v1/tickets, /tickets/{id} | 工单 CRUD；GET 支持 status/group/keyword 筛选 |
| POST | /api/v1/tickets/{id}/recommend | 分派推荐 Agent 触发 |
| POST | /api/v1/tickets/{id}/adopt | 采纳（改派/按历史方案回复）【人工确认点】 |
| POST | /api/v1/tickets/batch-confirm | 同源批量合并确认【人工确认点】 |
| POST | /api/v1/tickets/{id}/effectiveness | 二线有效性回填【人工确认点】 |
| CRUD | /api/v1/faq/candidates, /faq/versions | 候选管理与版本对比 |
| POST | /api/v1/faq/candidates/{id}/confirm | 候选复核生效【人工确认点】 |
| POST | /api/v1/kb/documents | 上传文档（触发分块入库） |
| GET | /api/v1/kb/documents/{id}/chunks | 分块预览 |
| GET | /api/v1/kb/search | 独立检索（返回片段/来源/分数） |
| DELETE | /api/v1/kb/documents/{id} | 删除并同步向量 |
| POST | /api/v1/chat/sessions / messages | 会话（含记忆）与提问 |
| GET | /api/v1/chat/sessions/{id}/history | 会话历史 |
| POST | /api/v1/agents/{agent_id}/run | 运行智能体（Router 总入口 = /api/v1/agents/router/run） |
| GET | /api/v1/agents/exec-records/{id} | 执行记录摘要（模型/耗时/工具次数/步骤数）+ `langsmith_run_id` 与 trace 跳转链接；决策步骤在 LangSmith 查看 |
| CRUD | /api/v1/eval/cases；POST /eval/run | 评估用例管理；运行选中/全部启用用例 |
| CRUD | /api/v1/models, POST /models/{id}/test | 模型服务管理与连通性测试 |
| CRUD | /api/v1/system/roles, /roles/{id}/permissions | 角色权限矩阵（保存后需重新登录生效） |
| GET | /api/v1/system/dicts, /system/logs | 数据字典、操作日志 |

## 出参红线
工单与用户相关接口：员工姓名/工号必须经 desensitize()；禁止直接返回 ORM 对象或原始字典。
```

## 11. 规范四：agent_spec.md（智能体与工具契约）

```markdown
# agent_spec.md — 智能体、工具与 MCP 规范
> 渐进披露：只在「Agent/MCP 开发」阶段 Read。

## 5 个智能体（架构/定位/工具/确认点）
| # | 名称 | 架构 | 定位 | 工具 | 确认点 |
| 1 | 分派推荐 | ReAct | 推荐分组+相似历史方案摘要 | ticket_query(MCP)、rag_search、ticket_batch_group、weather_query | 采纳/改派由一线点击 |
| 2 | FAQ 候选整理 | Plan & Execute | 已验收闭环工单→FAQ 候选草稿 | rag_search、faq_propose(MCP,写) | 主管复核生效 |
| 3 | 服务台总入口 | Router + Skill | 统一入口意图路由 | Skill：分派/知识问答/台账查询/周报（均可调 RAG） | Skill 内部确认点 |
| 4 | 知识问答 | RAG 链路 | 引用可溯源、资料不足明说 | rag_search、rag_cite | 无（只读） |
| 5 | 周报分析 | LangGraph | 归因统计/错分趋势/FAQ 回流周报 | ticket_query(MCP)、rag_search、builtin 统计 | 报告人工导出 |

- LangGraph 图节点：取数→归因统计→汇总→撰写→自检（每节点作用可标注，供讲解）
- 每个智能体都能调用 RAG（A-07）；Router 下 ≥3 个 Skill，各管一类业务
- 项目不集成 Coze/Dify（项目规定）

## 工具契约（权限→参数→handler 顺序校验）
| 工具 | 权限码 | 读写 | 参数 schema 要点 | 部署 |
| rag_search | kb:chat | 只读 | query/top_k/filters/**reason**（必填，一句话说明为什么检索） | 进程内 |
| ticket_query | ticket:query | 只读 | keyword/group/status/batch_id/limit/**reason** | MCP Server |
| ticket_batch_group | ticket:query | 只读 | time_window/similarity_threshold/**reason** | 进程内 |
| weather_query | ticket:query | 只读 | campus/**reason**（第三方 Open-Meteo 只读 API；超时/报错降级为"无天气信息"，不编造） | 进程内 |
| faq_propose | faq:propose | 写·需确认 | title/content/source_event_ids/**reason** | MCP Server |
- `reason` 为必填参数：它不是给用户看的，是让 LangSmith trace 里每一步都带"为什么调这个工具"，否则 trace 只有入参出参，面试问"这一步为什么选它"就答不上
- MCP：mcp SDK 建 Server（FastMCP），LangChain MCP 客户端调用；须能说清 MCP 与 Function Calling 的区别（A-02）
- 写工具返回必须带「待人工确认」状态，确认动作只存在 REST 接口（A-05/C-04）

## 执行边界（A-06）与可观测
- 最多连续 5 次工具调用自动停；工具失败老实报「系统不可用」；信息不足主动反问；不许把失败说成成功
- 每次运行写 ai_exec_record：模型/耗时/工具次数/步数/结果状态/**langsmith_run_id**；**决策步骤只在 LangSmith Trace 查看（在线，APAC 区域）**，本地不另建步骤表
- 智能体 span 命名规范（否则 trace 读不懂）：`agent:<id>` → `llm:<用途>` / `tool:<name>` / `skill:<name>`；Router 的路由结果与置信度写 span metadata，Plan&Execute 的 plan 作为消息内容输出，LangGraph 节点名即步骤名
- 会话记忆：同一 session_id 持续注入历史（近 K 轮全文+更早摘要），新建会话重置
```

## 12. 规范五：rag_spec.md（RAG 链路与评估）

```markdown
# rag_spec.md — RAG 链路与评估口径
> 渐进披露：只在「RAG 开发」阶段 Read。

## 链路
文档上传（md/txt/pdf）→ 解析 → 分块（chunk_size/overlap 可配，默认 500/100，须说明理由）→
向量化入库（rag_chunk 元数据 + Chroma collection）→ 检索 → 上下文组装 → 带引用回答

## 可逐类应用并观察的优化（R-04，评分点）
1. 检索前：分块参数对比（长度/重叠）；查询转换（重写/扩展/子查询）
2. 检索中：混合检索（稠密向量 + BM25 稀疏）、多路召回
3. 检索后：重排序 Re-ranking
4. 每类须能在问答评估页开关对比并记录未命中分析

## 回答与引用
- 回答必须标注引用（文档名+片段序号/页码），引用可核对（R-06）
- 资料不足必须明说，不伪造出处（R-07）；检索无结果与模型失败分开反馈
- 删除/更新文档后同步删除向量，失效内容不再进入检索（R-08）

## 评估（R-09 / 文档一 4.5）
- 固定 ≥10 用例：6 直答 + 2 同义改写 + 2 资料未覆盖；用例字段：问题/预期检索/最低来源要求/启用状态
- 指标：Top-K 检索命中率（K 固定并说明）、有依据回答比例、无依据问题处理
- 目标 ≥75%；结果记录在 eval_run 并支持人工判定
```

## 13. 结课验收清单（harness 使用，继承医疗版口径改造）

- [ ] 能复述 8 条硬规则、6 个子代理角色、当前阶段该读的规范（钩子维护红线为 5.4 独立小节，不计入 8 条）
- [ ] 钩子自测脚本在仓库内，一条命令可复跑；五条用例（3 拦 + 2 放行）退出码全对
- [ ] RAG 阶段只 Read 了 rag_spec.md；Agent 阶段只 Read 了 agent_spec.md（`/context` 可见 token 分布）
- [ ] 前端 / 后端 / AI 引擎三个子代理同轮并行，各自只改自己的目录
- [ ] compliance-reviewer 只出问题清单，没有改代码
- [ ] 高危 SQL、敏感字段明文、未确认写工具调用三者均被 PreToolUse 拦截（退出码 2）
- [ ] 新规则进入对应技能，当日日志有 append 记录，`/harness-verify` 复跑通过
- [ ] 技能清单逐个标注「在用 / 合并 / 下线」
- [ ] 能对着目录讲清六大组件各自落在哪个文件、哪一步动作
- [ ] 能说清配置级只读与物理只读的区别，以及 permissions 为什么不能单独当硬护栏
