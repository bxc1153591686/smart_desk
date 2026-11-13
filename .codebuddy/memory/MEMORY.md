# MEMORY.md — 智服台 SmartDesk 长期记忆

> 只记：表结构决议、口径决议、踩坑结论。每条保留「为什么这么定」一句话。
> 可从代码/git log 推导的细节（文件路径、函数名）不记。≤3000 字符，原地更新。

## 表结构决议
- 表清单固定 4 组 20 张（系统 6 / 业务 6 / AI 4 / RAG 2）。**为什么**：文档二 4 组表要求，且避免评估/步骤类数据膨胀出第 21 张。
- 决策步骤不建本地步骤表，只走 LangSmith Trace，`ai_exec_record` 存 `langsmith_run_id` 做跳转。**为什么**：步骤表必然演变成"自建 trace"，与 LangSmith 口径冲突且难维护。
- `biz_ticket_event`、`ai_exec_record` 只增不改（无 `update_at`/`is_deleted`）。**为什么**：一个是状态历史、一个是执行审计，改了就失去可追溯性。
- `biz_faq_version(doc_key, version_no)` 联合唯一、只增不减。**为什么**：FAQ 回滚靠"新增版本"而不是改旧版本。
- 向量本体在 Chroma，`rag_chunk` 只存文本/位置/序号；删文档必须同步删向量。**为什么**：MySQL 存向量无法做混合检索与索引重建。

## 口径决议
- 6 个子代理（医疗版 4 + 新增 ai-engine-dev + 沿用 compliance-reviewer），靠 `tools` 白名单 + `permissions.deny` 做配置级隔离，**真正硬拦靠 PreToolUse 钩子**。**为什么**：配置级隔离可被绕过，退出码 2 不可绕过。
- 人工确认只存在于 REST 接口；Agent 侧写工具返回「待人工确认」。**为什么**：兑现 B2 红线"写操作必须人工确认"，也是 A-06 执行边界的工程实证。
- 工具参数 `reason` 必填。**为什么**：让 LangSmith trace 每步都带"为什么调这个工具"，否则 trace 只有入参出参。
- 不集成 Coze/Dify，模型路由仅限本地 Ollama / DashScope / DeepSeek。**为什么**：项目规定，且外部低代码平台会绕过人工确认点。
- MySQL 口令等本机值只进 `CODEBUDDY.local.md` 与 `.env`，均不入库。**为什么**：`CODEBUDDY.md` 要提交，写入密钥等于泄漏。
- 硬规则固定 8 条，钩子维护单独成节（harness 自维护 ≠ 项目级约束）。技能清单可增至 10 项，第 7 节清单是基线不是上限，但阶段末必须给「保留 / 合并 / 下线」结论。**为什么**：合并硬规则会破坏「能复述 8 条硬规则」验收口径；技能升级是第 6 节反馈循环的既定路径。

## 踩坑结论
- 钩子脚本必须对"非 JSON / 空 stdin"放行（exit 0）。**为什么**：否则任何非目标工具的调用都会被莫名拦死。
- 敏感字段检查必须放过类型声明与 ORM 声明（`user_name: str`、`Column(...)`），只拦真实取值。**为什么**：首版会把 Pydantic Schema 与建表脚本全拦掉。
- Windows 控制台默认 GBK，脚本内 `sys.stderr.reconfigure(encoding="utf-8")`。**为什么**：否则中文拦截原因乱码，看不清为什么被拦。

## 待办
- 阶段末对 9 个技能标注「在用 / 合并 / 下线」，结果写当日日志。
