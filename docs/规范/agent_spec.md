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
