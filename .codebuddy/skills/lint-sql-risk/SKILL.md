---
name: lint-sql-risk
description: SQL 风险清单（高危 DDL/DML、缺索引、全表更新、事务漏边界）。数据库设计与后端数据访问阶段加载。
source: 继承医疗版教学骨架
status: 在用
---

# lint-sql-risk — SQL 风险清单

## 作用
在任何 SQL 落盘或执行前做一次风险自查，减少"跑完才发现"的返工。

## 使用时机
- 数据库设计阶段（渐进披露表明确要求同时加载）
- 写 Repository / 原生 SQL / 迁移脚本时
- 排查慢查询或数据不一致时

## 检查项
1. 高危 DDL：`DROP` / `ALTER` / `TRUNCATE` 一律先出脚本 + 人工确认；`guard_sql.py` 命中即退出码 2。
2. 高危 DML：`UPDATE` / `DELETE` 必须带 `WHERE`；批量操作必须先在事务内并标注影响行数上限。
3. 禁止 `SELECT *` 进业务代码（显式列名，防表结构变更炸接口）。
4. 查询字段与 `WHERE`/`ORDER BY` 列是否有索引支撑；高频筛选（`status`、`assigned_group`、`batch_id`、`create_at`）必须有索引评估结论。
5. 关联查询注意 `N+1`：Repository 层批量取数，不在循环里查库。
6. 事务边界：状态流转 + 事件写入 + 工具调用记录必须在同一事务；事务内不做网络/LLM 调用。
7. 禁止字符串拼接 SQL；参数化绑定，杜绝注入。
8. 分页深翻需 `WHERE id > last_id` 或明确 `LIMIT/OFFSET` 可接受范围。
9. append-only 表（`biz_ticket_event`、`ai_exec_record`）不得出现 `UPDATE` / `DELETE` 语句。
