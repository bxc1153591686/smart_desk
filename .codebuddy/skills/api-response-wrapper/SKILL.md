---
name: api-response-wrapper
description: 统一返回 {code,msg,data} 封装与全局异常处理规范。接口开发阶段加载，防止各接口返回结构漂移。
source: 继承医疗版教学骨架
status: 在用
---

# api-response-wrapper — 统一响应与全局异常

## 作用
保证所有接口出参结构一致，异常不裸抛，前端剥壳逻辑只需实现一次。

## 使用时机
- 写任何新接口（渐进披露表「接口开发」阶段）
- 新增业务异常类型时
- 前端联调报"返回结构不对"时

## 检查项
1. 成功响应统一 `ApiResponse[T] = {code: int, msg: str, data: T}`；`code` 与 HTTP 状态码语义对齐（200/400/401/403/404/500）。
2. 禁止直接 `return ORM 对象 / 原始 dict / Query 结果`；必须经 Pydantic `Out` 模型序列化。
3. 业务异常统一抛 `BizException(code, msg)`，由全局 handler 转标准响应；禁止在 Router 内 `try/except` 吞掉再拼 dict。
4. 参数校验失败（Pydantic `ValidationError`）由全局 handler 统一转 400，不泄漏内部字段路径堆栈。
5. 未捕获异常兜底 500，`msg` 不含堆栈与 SQL 语句；详细堆栈只进日志。
6. `data` 为空时返回 `null` 而非 `{}`；列表接口空结果返回 `{items: [], total: 0}`。
7. 分页/列表结构、字典项结构在所有模块复用同一套 Schema，不各写一套。
8. 前端 `request.ts` 剥壳逻辑与后端结构一一对应，改结构必须同步前端。
