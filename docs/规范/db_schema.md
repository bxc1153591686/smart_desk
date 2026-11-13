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
