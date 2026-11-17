"""用户管理业务：CRUD + 密码重置 + 出参脱敏。

两条只在这里做的校验（DB 层做不到）：
1. 不能删/停用/降级最后一个可用管理员——否则系统管理页从此无人能进；
2. 不能删除或停用自己——手滑点错就把自己锁在门外。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.core.security import hash_password, verify_password
from app.models.role import SysRole
from app.models.user import SysUser
from app.repositories.role_repo import RoleRepository
from app.repositories.user_repo import UserRepository
from app.schemas.user import UserCreateIn, UserOut, UserProfileOut, UserUpdateIn
from app.services import op_log_service
from app.services.ticket_rules import GROUP_LABEL
from app.utils.desensitize import mask_employee_no, mask_name

ADMIN_ROLE_CODE = "admin"


def to_out(user: SysUser, role_code: str, role_name: str) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        name=mask_name(user.name) or "",
        employee_no=mask_employee_no(user.employee_no),
        role_id=user.role_id,
        role_code=role_code,
        role_name=role_name,
        campus=user.campus,
        expert_group=user.expert_group,
        status=user.status,
        last_login_at=user.last_login_at,
        create_at=user.create_at,
    )


def to_profile(user: SysUser, role_code: str, role_name: str, perms: list[str]) -> UserProfileOut:
    return UserProfileOut(
        id=user.id,
        username=user.username,
        name=mask_name(user.name) or "",
        role_code=role_code,
        role_name=role_name,
        campus=user.campus,
        expert_group=user.expert_group,
        expert_group_name=GROUP_LABEL.get(user.expert_group or "", user.expert_group)
        if user.expert_group
        else None,
        perms=perms,
    )


class UserService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = UserRepository(db)
        self.roles = RoleRepository(db)

    async def list_users(
        self,
        *,
        offset: int,
        limit: int,
        keyword: str | None = None,
        role_id: int | None = None,
        status: int | None = None,
    ) -> tuple[list[UserOut], int]:
        rows, total = await self.repo.list_page(
            offset=offset, limit=limit, keyword=keyword, role_id=role_id, status=status
        )
        return [to_out(u, code, name) for u, code, name in rows], total

    async def get_user(self, user_id: int) -> UserOut:
        user = await self.repo.get_by_id(user_id)
        if user is None:
            raise BizException(ErrorCode.USER_NOT_FOUND, "用户不存在", 404)
        role = await self.roles.get_by_id(user.role_id)
        return to_out(user, role.code if role else "", role.name if role else "")

    async def create(self, data: UserCreateIn, operator: CurrentUser, ip: str | None) -> UserOut:
        if await self.repo.exists_username(data.username):
            raise BizException(ErrorCode.USER_EXISTS, "登录名已存在")
        role = await self.roles.get_by_id(data.role_id)
        if role is None:
            raise BizException(ErrorCode.PARAM_INVALID, "角色不存在")

        user = SysUser(
            username=data.username,
            name=data.name,
            employee_no=data.employee_no,
            password_hash=hash_password(data.password),
            role_id=data.role_id,
            campus=data.campus,
            expert_group=data.expert_group,
            status=data.status,
        )
        self.repo.add(user)
        await self.db.flush()  # 拿自增 id 写审计，事务仍由本方法统一提交

        await op_log_service.record(
            self.db,
            operator,
            module="system:user",
            action="create",
            target=f"user:{user.id}",
            detail={"username": user.username, "role": role.code},
            ip=ip,
        )
        await self.db.commit()
        # 服务端默认值（create_at/update_at）在 INSERT 时不回传，异步会话里惰性加载会报
        # MissingGreenlet，所以提交后显式 refresh 一次，再交给出参模型
        await self.db.refresh(user)
        return to_out(user, role.code, role.name)

    async def update(
        self, user_id: int, data: UserUpdateIn, operator: CurrentUser, ip: str | None
    ) -> UserOut:
        user = await self.repo.get_by_id(user_id)
        if user is None:
            raise BizException(ErrorCode.USER_NOT_FOUND, "用户不存在", 404)

        old_role = await self.roles.get_by_id(user.role_id)
        new_role = old_role
        if data.role_id is not None and data.role_id != user.role_id:
            new_role = await self.roles.get_by_id(data.role_id)
            if new_role is None:
                raise BizException(ErrorCode.PARAM_INVALID, "角色不存在")
            await self._guard_last_admin(user, old_role, "降级")

        if data.status == 0 and user.status == 1:
            if user.id == operator.id:
                raise BizException(ErrorCode.PARAM_INVALID, "不能停用自己的账号")
            await self._guard_last_admin(user, old_role, "停用")

        changed: dict[str, object] = {}
        for field in ("name", "employee_no", "campus", "expert_group", "status"):
            value = getattr(data, field)
            if value is not None and value != getattr(user, field):
                setattr(user, field, value)
                # 姓名/工号是敏感字段，审计里只记"改过"，不记旧值与新值
                changed[field] = "***" if field in {"name", "employee_no"} else value
        if new_role is not None and new_role.id != user.role_id:
            changed["role"] = new_role.code
            user.role_id = new_role.id

        await op_log_service.record(
            self.db,
            operator,
            module="system:user",
            action="update",
            target=f"user:{user.id}",
            detail=changed or None,
            ip=ip,
        )
        await self.db.commit()
        return to_out(user, new_role.code if new_role else "", new_role.name if new_role else "")

    async def delete(self, user_id: int, operator: CurrentUser, ip: str | None) -> None:
        user = await self.repo.get_by_id(user_id)
        if user is None:
            raise BizException(ErrorCode.USER_NOT_FOUND, "用户不存在", 404)
        if user.id == operator.id:
            raise BizException(ErrorCode.PARAM_INVALID, "不能删除自己的账号")
        await self._guard_last_admin(user, await self.roles.get_by_id(user.role_id), "删除")

        # 软删：工单的 reporter_id / assignee_id 还指着这个 id，物理删会让历史记录失去归属
        user.is_deleted = 1
        await op_log_service.record(
            self.db,
            operator,
            module="system:user",
            action="delete",
            target=f"user:{user.id}",
            detail={"username": user.username},
            ip=ip,
        )
        await self.db.commit()

    async def reset_password(
        self, user_id: int, new_password: str, operator: CurrentUser, ip: str | None
    ) -> None:
        user = await self.repo.get_by_id(user_id)
        if user is None:
            raise BizException(ErrorCode.USER_NOT_FOUND, "用户不存在", 404)
        user.password_hash = hash_password(new_password)
        await op_log_service.record(
            self.db,
            operator,
            module="system:user",
            action="reset-password",
            target=f"user:{user.id}",
            ip=ip,
        )
        await self.db.commit()

    async def change_password(
        self,
        operator: CurrentUser,
        old_password: str,
        new_password: str,
        ip: str | None,
    ) -> None:
        user = await self.repo.get_by_id(operator.id)
        if user is None:
            raise BizException(ErrorCode.USER_NOT_FOUND, "用户不存在", 404)
        if not verify_password(old_password, user.password_hash):
            raise BizException(ErrorCode.BAD_CREDENTIALS, "原密码不正确")
        user.password_hash = hash_password(new_password)
        await op_log_service.record(
            self.db,
            operator,
            module="auth",
            action="change-password",
            target=f"user:{user.id}",
            ip=ip,
        )
        await self.db.commit()

    async def _guard_last_admin(self, user: SysUser, role: SysRole | None, action: str) -> None:
        if role is None or role.code != ADMIN_ROLE_CODE:
            return
        # 行锁读出当前启用管理员，锁一直持有到本方法后续的 commit。
        # 这样并发的两个删除/降级请求不会各自数到 2 个管理员后把所有管理员清空。
        active_ids = await self.repo.active_admin_ids_for_update(role.id)
        if len(active_ids) <= 1:
            raise BizException(
                ErrorCode.PARAM_INVALID, f"系统至少保留一个启用的管理员，无法{action}"
            )
