"""认证业务：登录、注册、刷新、当前用户。

refresh 的语义：用 refresh_token 换一对新 token。换的时候**重新读库里的角色矩阵**，
所以"改完权限重新登录生效"有两条路——重新输密码，或者等 access 过期后自动刷新。
两条都会拿到新快照，不会出现"改了矩阵但页面按钮还是旧的"这种长时间不一致。
"""

import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.user import SysUser
from app.repositories.role_repo import RoleRepository
from app.repositories.user_repo import UserRepository
from app.schemas.auth import LoginIn, RegisterIn, TokenOut
from app.schemas.user import UserProfileOut
from app.services import op_log_service
from app.services.user_service import to_profile

logger = logging.getLogger("smartdesk.auth")

# 自助注册只能拿到最小权限角色；谁能进哪个模块由管理员在矩阵里给
DEFAULT_REGISTER_ROLE = "viewer"


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = UserRepository(db)
        self.roles = RoleRepository(db)

    async def _issue(self, user: SysUser, role_code: str, role_name: str) -> TokenOut:
        perms = await self.roles.permission_codes(user.role_id)
        access, expires_in = create_access_token(
            user_id=user.id,
            username=user.username,
            name=user.name,
            role_code=role_code,
            perms=perms,
        )
        return TokenOut(
            access_token=access,
            refresh_token=create_refresh_token(user_id=user.id),
            expires_in=expires_in,
            user=to_profile(user, role_code, role_name, perms),
        )

    async def login(self, data: LoginIn, ip: str | None) -> TokenOut:
        user = await self.repo.get_by_username(data.username)
        # 用户不存在与密码错误返回同一句提示：避免被用来枚举登录名
        if user is None or not verify_password(data.password, user.password_hash):
            logger.info("登录失败 username=%s ip=%s", data.username, ip)
            raise BizException(ErrorCode.BAD_CREDENTIALS, "用户名或密码错误", 401)
        if user.status != 1:
            raise BizException(ErrorCode.FORBIDDEN, "账号已停用，请联系管理员", 403)

        role = await self.roles.get_by_id(user.role_id)
        if role is None:
            raise BizException(ErrorCode.PARAM_INVALID, "账号角色配置异常，请联系管理员")

        user.last_login_at = datetime.now()
        await op_log_service.record(
            self.db,
            CurrentUser(
                id=user.id,
                username=user.username,
                name=user.name,
                role_code=role.code,
                perms=frozenset(),
            ),
            module="auth",
            action="login",
            target=f"user:{user.id}",
            ip=ip,
        )
        await self.db.commit()
        return await self._issue(user, role.code, role.name)

    async def register(self, data: RegisterIn, ip: str | None) -> TokenOut:
        if await self.repo.exists_username(data.username):
            raise BizException(ErrorCode.USER_EXISTS, "登录名已存在")
        role = await self.roles.get_by_code(DEFAULT_REGISTER_ROLE)
        if role is None:
            raise BizException(ErrorCode.INTERNAL_ERROR, "默认角色缺失，请先执行 seed", 500)

        user = SysUser(
            username=data.username,
            name=data.name,
            employee_no=data.employee_no,
            password_hash=hash_password(data.password),
            role_id=role.id,
            campus=data.campus,
        )
        self.repo.add(user)
        await self.db.flush()
        await op_log_service.record(
            self.db,
            CurrentUser(
                id=user.id,
                username=user.username,
                name=user.name,
                role_code=role.code,
                perms=frozenset(),
            ),
            module="auth",
            action="register",
            target=f"user:{user.id}",
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(user)
        return await self._issue(user, role.code, role.name)

    async def refresh(self, refresh_token: str) -> TokenOut:
        payload = decode_token(refresh_token, expected="refresh")
        user = await self.repo.get_by_id(int(payload["sub"]))
        if user is None or user.status != 1:
            raise BizException(ErrorCode.UNAUTHORIZED, "账号不可用，请重新登录", 401)
        role = await self.roles.get_by_id(user.role_id)
        if role is None:
            raise BizException(ErrorCode.PARAM_INVALID, "账号角色配置异常，请联系管理员")
        return await self._issue(user, role.code, role.name)

    async def profile(self, current: CurrentUser) -> UserProfileOut:
        user = await self.repo.get_by_id(current.id)
        if user is None:
            raise BizException(ErrorCode.USER_NOT_FOUND, "用户不存在", 404)
        role = await self.roles.get_by_id(user.role_id)
        # 权限码用 token 快照，不用库里最新的：与 get_current_user 的判定口径保持一致
        return to_profile(
            user,
            role.code if role else current.role_code,
            role.name if role else "",
            sorted(current.perms),
        )
