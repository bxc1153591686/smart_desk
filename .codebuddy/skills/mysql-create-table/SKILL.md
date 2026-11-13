---
name: mysql-create-table
description: MySQL 8 建表脚本要点（字符集/引擎/索引/约束/软删除/append-only）。数据库设计阶段加载，防止建表遗漏约定字段与索引。
source: 继承医疗版（PostgreSQL → MySQL 改造）
status: 在用
---

# mysql-create-table — 建表脚本要点

## 作用
固化 4 组 20 张表的建表口径，让草案一次成型、少来回改。

## 使用时机
- 数据库设计阶段出建表草案
- Alembic 迁移脚本生成前对照
- 评审表结构时

## 检查项
1. 库/表字符集 `utf8mb4`、排序规则 `utf8mb4_0900_ai_ci`；引擎 `InnoDB`。
2. 通用字段全量：`id BIGINT PK AUTO_INCREMENT`、`create_at DATETIME DEFAULT CURRENT_TIMESTAMP`、`update_at DATETIME ... ON UPDATE CURRENT_TIMESTAMP`、`is_deleted TINYINT DEFAULT 0`。
3. 例外确认：`biz_ticket_event` 与 `ai_exec_record` 只增不改，**不加** `update_at` / `is_deleted`。
4. 唯一索引到位：`biz_ticket.ticket_no`；`biz_faq_version(doc_key, version_no)` 联合唯一；`rag_chunk(document_id, chunk_index)` 联合唯一。
5. 状态字段用 `VARCHAR + CHECK`（或字典表约束）兜底枚举，取值与 `requirements.md` 状态机一致，不写魔法数字。
6. 软删除查询默认带 `is_deleted = 0`，Repository 层统一处理，不在各处手写。
7. 不自动加外键，关联关系在 Service/Repository 保证；需加时必须人工评估后单独说明。
8. 金额/计数类字段用 `DECIMAL` 或 `BIGINT`，不用 `FLOAT`；时间字段一律 `DATETIME`，不用字符串。
9. 建表脚本先落文件再交人工确认执行；不得命令行直执行（`guard_sql.py` 会拦截）。
