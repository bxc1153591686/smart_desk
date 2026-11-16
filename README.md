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
```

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
