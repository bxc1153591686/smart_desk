"""分页参数与 offset 换算，供所有列表接口复用。

为什么把上限锁在 100：文档二要求列表可用且不能被一次拉爆；前端 ProTable 默认 20，
内网单表 12.6 万行工单，不设上限时一个 page_size=10000 的请求会拖慢整个服务。
"""

from typing import Annotated

from fastapi import Depends, Query

from app.core.response import PageResult


class PageQuery:
    def __init__(
        self,
        page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1,
        page_size: Annotated[int, Query(ge=1, le=100, description="每页条数，最大 100")] = 20,
    ) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size

    def wrap(self, items: list, total: int) -> PageResult:
        return PageResult(items=items, total=total, page=self.page, page_size=self.page_size)


PageDep = Annotated[PageQuery, Depends()]
