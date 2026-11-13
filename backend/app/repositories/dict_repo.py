"""数据字典访问。前端所有下拉都走这里，避免枚举散落在 Vue 组件里。"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dict import SysDict


class DictRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_by_type(self, dict_type: str | None = None) -> list[SysDict]:
        stmt = select(SysDict).where(SysDict.is_deleted == 0)
        if dict_type:
            stmt = stmt.where(SysDict.dict_type == dict_type)
        stmt = stmt.order_by(SysDict.dict_type, SysDict.sort, SysDict.id)
        return list((await self.db.execute(stmt)).scalars())

    async def get_by_id(self, item_id: int) -> SysDict | None:
        stmt = select(SysDict).where(SysDict.id == item_id, SysDict.is_deleted == 0)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def exists(self, dict_type: str, dict_key: str, *, exclude_id: int | None = None) -> bool:
        stmt = (
            select(func.count())
            .select_from(SysDict)
            .where(SysDict.dict_type == dict_type, SysDict.dict_key == dict_key)
        )
        if exclude_id is not None:
            stmt = stmt.where(SysDict.id != exclude_id)
        return (await self.db.execute(stmt)).scalar_one() > 0

    def add(self, item: SysDict) -> SysDict:
        self.db.add(item)
        return item
