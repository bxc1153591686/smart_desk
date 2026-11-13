---
name: fastapi-rest-router
description: FastAPI Router 分层与状态码规范。接口开发阶段加载，约束 Router 只做参数校验与响应封装、业务规则留在 Service。
source: 继承医疗版教学骨架改造
status: 在用
---

# fastapi-rest-router — Router 分层与状态码规范

## 作用
规定 `/api/v1` 下 Router 的写法与层次边界，确保「Router 薄、Service 厚」不被破坏。

## 使用时机
- 新增或修改接口时（渐进披露表「接口开发」阶段）
- 评审后端代码时核对分层

## 检查项
1. Router 文件只做：路径/方法声明、依赖注入（`get_db`、`get_current_user`、`require_permission`）、调用 Service、返回统一响应；不写业务判断、不开事务、不直接访问 ORM。
2. 分层调用链只允许 `Router → Service → Repository → Model`，无跨层（Router 不 import Repository，Service 不持有 `Session` 之外的越界依赖）。
3. 权限码取自 `core/permissions.py` 常量（模块.动作），禁止硬编码角色名。
4. HTTP 语义：`POST` 新建/动作、`GET` 查询、`PUT/PATCH` 更新、`DELETE` 删除；批量确认类动作用 `POST /resources/batch-confirm`。
5. 状态码口径与 `api_spec.md` 一致：200 成功 / 400 参数 / 401 未登录 / 403 无权限 / 404 不存在 / 500 内部异常。
6. 分页参数统一 `page`、`page_size`，返回 `{items, total, page, page_size}` 结构放在 `data` 内。
7. 路由注册集中在 `api/v1/__init__.py` 聚合，前缀 `/api/v1` 不在各模块重复声明。
8. 依赖注入复用而非重复定义（`get_current_user` 不写多份）。
