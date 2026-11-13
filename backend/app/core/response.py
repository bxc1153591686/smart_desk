"""统一响应结构：{code, msg, data}（api_spec.md 第 4 行）。

为什么用 Pydantic 泛型而不是手写 dict：
- 泛型 ApiResponse[T] 能让 OpenAPI 文档生成出真实 data 结构，前端 openapi-typescript
  可直接生成类型；手写 dict 会让 /docs 里 data 变成 object。
- 业务成功一律 code=0，非 0 由前端拦截器统一报错（前后端契约）。
- 泛型采用 PEP 695 语法（Python 3.13 基线），已实测 Pydantic 2.14 支持。
"""

from pydantic import BaseModel, Field


class ApiResponse[T](BaseModel):
    code: int = Field(default=0, description="0 表示成功，非 0 为业务错误码")
    msg: str = Field(default="ok", description="给人看的提示语")
    data: T | None = Field(default=None, description="业务数据")

    @classmethod
    def ok(cls, data: T | None = None, msg: str = "ok") -> "ApiResponse[T]":
        return cls(code=0, msg=msg, data=data)


class PageResult[T](BaseModel):
    """分页结果：与前端 PageResult<T> 对齐（items/total/page/page_size）。"""

    items: list[T] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
