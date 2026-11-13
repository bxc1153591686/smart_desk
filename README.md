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
