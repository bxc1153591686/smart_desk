---
name: mcp-tool-contract
description: 工具契约三段校验（权限→参数→handler）与 MCP Server 编写规范，对齐 docs/规范/agent_spec.md。Agent/MCP 开发阶段加载。
source: 新增（本项目）
status: 在用
---

# mcp-tool-contract — 工具契约与 MCP Server

## 作用
保证每个工具调用都经过契约网关，权限、参数、执行三段不可跳步，写操作必须留人工确认口。

## 使用时机
- Agent/MCP 开发阶段（渐进披露表明确只配 `agent_spec.md` + 本技能 + `agent-react-loop`）
- 新增/修改任何工具时
- 运行台展示工具契约、评审 AI 引擎代码时

## 检查项
1. 工具必须注册进 `tools/registry.py`（名称/权限码/读写/参数 schema/handler）与 `tools/contract.py`；**禁止裸调 handler**。
2. 校验顺序固定：`权限码 → 参数 schema → handler`；权限码复用 RBAC 矩阵（模块.动作），不新造一套。
3. `reason` 为**必填**参数（一句话说明为什么检索/查询），使 LangSmith trace 每步都有决策理由。
4. 参数 schema 用 Pydantic 定义，非法参数进不到业务服务；`top_k`、`limit` 等必须有上限。
5. 只读/写标注在契约中声明；写工具（`faq_propose` 等）返回必须带「待人工确认」状态，`confirm` 只能由 REST 确认接口写入 true。
6. MCP Server 用 `mcp` SDK（FastMCP）实现：`ticket_query_server.py` 只读、`faq_propose_server.py` 写需确认；LangChain MCP 客户端接入。
7. 能说清 MCP 与 Function Calling 的区别（传输/进程边界/服务化 vs 进程内函数注册），作为对讲口径保留。
8. 工具失败返回结构化错误（`system_unavailable` 等），不把失败包装成成功。
9. 新增工具必须同步 `agent_spec.md` 工具契约表；新增写工具必须同步 `guard_agent_write.py` 的 `WRITE_TOOLS`。
