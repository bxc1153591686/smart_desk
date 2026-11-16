"""用户表数据访问：只拼语句、不 commit（事务归 Service）。"""

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.role import SysRole
from app.models.user import SysUser


def _not_deleted() -> Select:
    return select(SysUser).where(SysUser.is_deleted == 0)


class UserRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, user_id: int) -> SysUser | None:
        stmt = _not_deleted().where(SysUser.id == user_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_by_username(self, username: str) -> SysUser | None:
        stmt = _not_deleted().where(SysUser.username == username)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def exists_username(self, username: str, *, exclude_id: int | None = None) -> bool:
        # 软删除的行也算"占用"：唯一索引在 DB 层不分软删，复用同名会直接撞 1062
        stmt = select(func.count()).select_from(SysUser).where(SysUser.username == username)
        if exclude_id is not None:
            stmt = stmt.where(SysUser.id != exclude_id)
        return (await self.db.execute(stmt)).scalar_one() > 0

    async def list_page(
        self,
        *,
        offset: int,
        limit: int,
        keyword: str | None = None,
        role_id: int | None = None,
        status: int | None = None,
    ) -> tuple[list[tuple[SysUser, str, str]], int]:
        """返回 [(用户, 角色码, 角色名)] 与总数——列表页要展示角色名，避免前端二次请求。"""
        conds = [SysUser.is_deleted == 0]
        if keyword:
            like = f"%{keyword}%"
            conds.append(
                or_(
                    SysUser.username.like(like),
                    SysUser.name.like(like),
                    SysUser.employee_no.like(like),
                )
            )
        if role_id is not None:
            conds.append(SysUser.role_id == role_id)
        if status is not None:
            conds.append(SysUser.status == status)

        base = select(SysUser, SysRole.code, SysRole.name).join(
            SysRole, SysRole.id == SysUser.role_id
        )
        # total 必须与 rows 用同一套 JOIN 口径：若按 SysUser 裸表 count，role_id
        # 指向已软删/不存在角色的用户会算进 total 却不会出现在 rows 里，
        # 分页就会出现"总数对不上、末页空行"。
        total = (
            await self.db.execute(
                select(func.count())
                .select_from(SysUser)
                .join(SysRole, SysRole.id == SysUser.role_id)
                .where(*conds)
            )
        ).scalar_one()
        rows = (
            await self.db.execute(
                base.where(*conds).order_by(SysUser.id.desc()).offset(offset).limit(limit)
            )
        ).all()
        return [(r[0], r[1], r[2]) for r in rows], total

    async def names_by_ids(self, user_ids: list[int]) -> dict[int, str]:
        """批量取名，避免列表页按行查用户（N+1）。返回原值，脱敏在 Service 做。"""
        ids = [i for i in {*user_ids} if i]
        if not ids:
            return {}
        stmt = select(SysUser.id, SysUser.name).where(SysUser.id.in_(ids))
        return {uid: name for uid, name in (await self.db.execute(stmt)).all()}

    async def count_active_by_role(self, role_id: int) -> int:
        # 防止把最后一个可用管理员停用/删除，导致系统再也没人能进系统管理页
        stmt = (
            select(func.count())
            .select_from(SysUser)
            .where(
                SysUser.role_id == role_id,
                SysUser.status == 1,
                SysUser.is_deleted == 0,
            )
        )
        return (await self.db.execute(stmt)).scalar_one()

    async def active_admin_ids_for_update(self, role_id: int) -> list[int]:
        """行锁读出该角色下所有启用用户的主键，锁持有到调用方 commit 为止。

        为什么不能用 count_active_by_role 做守卫：它是普通读，两个并发请求可能
        同时数到 2 个管理员、各自删掉一个，结果一个都不剩（TOCTOU）。FOR UPDATE
        把这段区间串行化，后到的请求会等前者提交后看到最终人数。
        """
        stmt = (
            select(SysUser.id)
            .where(
                SysUser.role_id == role_id,
                SysUser.status == 1,
                SysUser.is_deleted == 0,
            )
            .with_for_update()
        )
        return list((await self.db.scalars(stmt)).all())

    def add(self, user: SysUser) -> SysUser:
        self.db.add(user)
        return user
