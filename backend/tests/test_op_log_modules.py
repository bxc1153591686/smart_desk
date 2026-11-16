"""操作日志页的模块下拉：数据源必须来自库里实际出现过的 module。

背景（2026-11-16）：前端把模块清单写死成 auth + 3 个 system:*，而真实数据里
主要是 ticket / kb / eval / agent / faq / model，导致"想看知识库的操作记录"根本
筛不出来。改成后端聚合 distinct module 后，这里守住两条不变式：
- 顺序按条数降序由仓储给出，Service 不得重排（重排会让每个模块的条数与位置对不上）；
- 空库返回空列表而不是抛错（新装环境的日志页要能正常打开）。
"""

from app.services.system_service import SystemService


class _FakeOpLogRepo:
    def __init__(self, rows: list[tuple[str, int]]) -> None:
        self._rows = rows

    async def count_by_module(self) -> list[tuple[str, int]]:
        return self._rows


def _service_with(rows: list[tuple[str, int]]) -> SystemService:
    svc = SystemService(db=None)  # type: ignore[arg-type] —— 本用例只碰仓储
    svc.logs = _FakeOpLogRepo(rows)  # type: ignore[assignment]
    return svc


async def test_modules_keep_repo_order_and_total() -> None:
    svc = _service_with([("kb", 47), ("ticket", 37), ("auth", 101)])

    items = await svc.list_log_modules()

    assert [i.module for i in items] == ["kb", "ticket", "auth"]
    assert [i.total for i in items] == [47, 37, 101]


async def test_modules_empty_when_no_logs() -> None:
    svc = _service_with([])

    assert await svc.list_log_modules() == []
