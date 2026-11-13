"""角色与权限数据访问。

矩阵读取走 sys_role_permission → sys_permission 的两段 join：
不缓存到进程内存，因为矩阵保存后要"下一次登录"才生效，缓存反而让语义更难解释。
"""

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.role import SysPermission, SysRole, SysRolePermission
from app.models.user import SysUser


class RoleRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, role_id: int) -> SysRole | None:
        stmt = select(SysRole).where(SysRole.id == role_id, SysRole.is_deleted == 0)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_by_code(self, code: str) -> SysRole | None:
        stmt = select(SysRole).where(SysRole.code == code, SysRole.is_deleted == 0)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_all(self) -> list[SysRole]:
        stmt = (
            select(SysRole)
            .where(SysRole.is_deleted == 0)
            .order_by(SysRole.is_builtin.desc(), SysRole.id.asc())
        )
        return list((await self.db.execute(stmt)).scalars())

    async def permission_codes(self, role_id: int) -> list[str]:
        stmt = (
            select(SysPermission.code)
            .join(SysRolePermission, SysRolePermission.permission_id == SysPermission.id)
            .where(SysRolePermission.role_id == role_id, SysPermission.is_deleted == 0)
            .order_by(SysPermission.id)
        )
        return list((await self.db.execute(stmt)).scalars())

    async def permission_ids(self, role_id: int) -> list[int]:
        stmt = select(SysRolePermission.permission_id).where(SysRolePermission.role_id == role_id)
        return list((await self.db.execute(stmt)).scalars())

    async def list_permissions(self) -> list[SysPermission]:
        stmt = (
            select(SysPermission)
            .where(SysPermission.is_deleted == 0)
            .order_by(SysPermission.module, SysPermission.id)
        )
        return list((await self.db.execute(stmt)).scalars())

    async def user_count(self, role_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(SysUser)
            .where(SysUser.role_id == role_id, SysUser.is_deleted == 0)
        )
        return (await self.db.execute(stmt)).scalar_one()

    async def replace_permissions(self, role_id: int, permission_ids: list[int]) -> None:
        """先删后插：矩阵是一份完整快照，逐条 diff 反而容易漏删。"""
        await self.db.execute(delete(SysRolePermission).where(SysRolePermission.role_id == role_id))
        if permission_ids:
            self.db.add_all(
                [SysRolePermission(role_id=role_id, permission_id=pid) for pid in permission_ids]
            )
