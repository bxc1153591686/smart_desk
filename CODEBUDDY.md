# CODEBUDDY.md — 智服台 SmartDesk Harness 唯一可信源

> 本文件为唯一可信源，任何规则变更先改这里。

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

## 钩子维护红线（PreToolUse 硬约束）
1. 钩子改动必须**双向自测**：正向用例 exit=2、反向用例 exit=0，正反各不少于两条；任一改动后全部重跑，不许只跑改动那条
2. 自测必须在 Git Bash 执行；PowerShell 管道编码（双重 BOM）会使结果失真，仅可作辅助
3. 钩子解析失败必须在 stderr 留痕「hook 输入解析失败：<原因>」后放行，禁止静默 exit 0——静默放行是本组件最坏的失败模式
4. 钩子固定用系统 Python（3.12，仅标准库）直接执行，不改用 `uv run python`：每次工具调用拉 uv 环境代价过大，且钩子必须独立于项目环境

## 文档同步（源 → 镜像）
- 唯一可信源：`E:\ai\项目制作\项目3\项目三V2\`（00-B2 修订题面卡片 / 01 设计方案 / 02 harness 方案 / 03 提示词方案 / 04 CodeBuddy 使用手册）。**方案只在该目录维护**
- 仓库 `docs/` 是**镜像，只读不改**：方案更新后整份覆盖，禁止逐行合并、禁止保留旧内容、禁止"删空行对齐"式手改（下次同步即丢改动）
- 同步后按「文件 / 源行数 / 镜像行数 / 源修改时间 / 镜像修改时间」五项核对，任一项不一致即视为未同步
- 仓库侧发现方案内容缺失，正确动作是**报告差异并等待覆盖同步**，禁止按理解补写——补写会让镜像变成第二可信源，此后无法判断谁对
- `docs/规范/` 五件套取自 02 方案第 8~12 节代码块，任何改动以 02 为准，不做仓库侧手写调整
