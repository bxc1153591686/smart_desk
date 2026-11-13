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
uv python install 3.13 && uv sync

# 2. 前端依赖（前端目录就绪后执行）
npm install
```
> 说明：`pyproject.toml` 要求 `requires-python >=3.13`。本机系统 `python` 为 3.12.15，仅用于运行
> `.codebuddy/hooks/*.py` 钩子（标准库实现，不依赖项目环境）；业务代码一律 `uv run`。

## 启动步骤
```bash
# 环境变量
cp .env.example .env      # 填入本机 MySQL 口令、模型 key、LangSmith key

# 后端（工作目录 backend/）
uv run uvicorn app.main:app --reload --port 8000

# 前端（工作目录 frontend/）
npm run dev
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
