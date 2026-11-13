-- 智服台 SmartDesk 建库脚本（只增不删）
-- 用途：本地/容器首次部署时创建业务库。表结构不在此文件建，统一走 Alembic 迁移。
-- 执行前须人工确认（db_schema.md 约定：建表先出 SQL 脚本人工确认）。
-- 执行命令（Git Bash）：
--   mysql -uroot -p < deploy/sql/01-init-database.sql

CREATE DATABASE IF NOT EXISTS `smartdesk`
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_0900_ai_ci;

-- 说明：
-- 1. 字符集必须 utf8mb4：工单里有中文与用户昵称，utf8mb3 存 4 字节字符（emoji）会截断报错。
-- 2. 排序规则用 0900_ai_ci（MySQL 8 默认，Unicode 9.0 支持更全），不用旧版 general_ci。
-- 3. 不在此处建用户与授权：本地用 root，容器部署时由 docker-compose 的 MYSQL_USER 注入。
