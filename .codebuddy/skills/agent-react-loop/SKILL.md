---
name: agent-react-loop
description: AgentBase 行为约束（≤5 次工具调用、失败终止、信息不足反问、执行记录与 span 命名）。Agent/MCP 开发阶段加载。
source: 新增（本项目）
status: 在用
---

# agent-react-loop — AgentBase 行为约束

## 作用
把"智能体不会自己乱转、不谎报成功"变成可检查的代码约束（A-06 执行边界的工程落地）。

## 使用时机
- 实现或修改任一智能体时（渐进披露表「Agent/MCP 开发」阶段）
- 运行台查看执行记录异常（步数过多、工具次数打满）时
- 合规评审核对执行边界时

## 检查项
1. 智能体一律继承 `agents/base.py` 的 `AgentBase`，不直接裸写 `while` 循环。
2. 最多连续 **5 次**工具调用自动停，停止原因可读（写进执行记录与返回值）。
3. 工具失败老实报「系统不可用」，**禁止把失败说成成功**；失败后按策略终止或降级，不无限重试。
4. 信息不足主动反问，反问也算一次决策，记入步骤数。
5. 每次运行写 `ai_exec_record`：agent_id、session_id、model、cost_ms、tool_calls、steps、result_status、`langsmith_run_id`。
6. 决策步骤只在 LangSmith Trace 查看，**本地不另建步骤表**（表清单固定 20 张）。
7. span 命名规范：`agent:<id>` → `llm:<用途>` / `tool:<name>` / `skill:<name>`；Router 的路由结果与置信度写 span metadata；Plan&Execute 的 plan 作为消息内容输出；LangGraph 节点名即步骤名。
8. 会话记忆：同 `session_id` 持续注入历史（近 K 轮全文 + 更早摘要），新建会话重置，不复用他人会话。
9. 写操作类工具调用必须带人工确认语义，Agent 侧不得自行置 `confirm=true`（`guard_agent_write.py` 兜底拦截）。
