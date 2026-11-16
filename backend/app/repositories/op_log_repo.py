"""操作日志访问：只增不改。"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.op_log import SysOpLog


class OpLogRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def add(self, log: SysOpLog) -> SysOpLog:
        self.db.add(log)
        return log

    async def list_page(
        self,
        *,
        offset: int,
        limit: int,
        module: str | None = None,
        username: str | None = None,
    ) -> tuple[list[SysOpLog], int]:
        conds = []
        if module:
            conds.append(SysOpLog.module == module)
        if username:
            conds.append(SysOpLog.username.like(f"%{username}%"))
        total = (
            await self.db.execute(select(func.count()).select_from(SysOpLog).where(*conds))
        ).scalar_one()
        rows = (
            await self.db.execute(
                select(SysOpLog)
                .where(*conds)
                .order_by(SysOpLog.id.desc())
                .offset(offset)
                .limit(limit)
            )
        ).scalars()
        return list(rows), total

    async def count_by_module(self) -> list[tuple[str, int]]:
        """各模块的日志条数，多的排前面：一个模块只要出现过就进下拉。"""
        rows = (
            await self.db.execute(
                select(SysOpLog.module, func.count())
                .group_by(SysOpLog.module)
                .order_by(func.count().desc(), SysOpLog.module)
            )
        ).all()
        return [(str(module), int(total)) for module, total in rows]
