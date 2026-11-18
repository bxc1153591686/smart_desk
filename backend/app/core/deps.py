"""依赖注入：数据库会话（get_db）+ 当前用户（get_current_user）+ 权限校验（require_permission）。

事务边界约定（技术规范）：
- Repository 只做语句构造，不 commit；
- Service 负责 commit，一次业务操作一个事务；
- get_db 只负责"出异常就回滚 + 关连接"，不替业务提交。

认证的两个约定：
- 角色与权限码取自 token 里的快照 → 改权限矩阵后必须重新登录才生效（设计 3.10）；
- 账号状态实时查库 → 停用/删除立即失效，不用等 token 过期。
"""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.exceptions import BizException, ErrorCode
from app.core.security import decode_token
from app.models.user import SysUser

# pool_pre_ping：MySQL 8 默认 8 小时断连，不 ping 会拿到已失效连接报 2006
# pool_recycle：与 wait_timeout 对齐，避免长连接被服务端单方面断开
# echo 用独立开关而不是跟 debug 绑：SQL 全量日志会淹没业务日志，演示时更难看出请求链路
engine = create_async_engine(
    settings.async_database_url,
    echo=settings.sql_echo,
    pool_pre_ping=True,
    pool_recycle=3600,
    pool_size=10,
    max_overflow=20,
)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,  # 提交后仍能读对象属性，否则 Out 模型序列化会触发懒加载
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


DbSession = Annotated[AsyncSession, Depends(get_db)]


# auto_error=False：HTTPBearer 默认在缺 token 时抛 403，语义错了（应是 401），
# 且返回结构是 {"detail": ...}，与 {code,msg,data} 契约不一致。
_bearer = HTTPBearer(auto_error=False, description="Bearer <access_token>")


@dataclass(frozen=True, slots=True)
class CurrentUser:
    """请求上下文里的当前用户：字段全部来自 token 快照，不持有 ORM 对象。"""

    id: int
    username: str
    name: str
    role_code: str
    perms: frozenset[str]
    # 二线负责的专业组（desk/network/app/account/hardware）。分派/处理时按此隔离：
    # 二线只能处理本组工单，避免各管一类的设计在接口层被绕过。
    expert_group: str | None = None

    def has(self, code: str) -> bool:
        # admin 直通：后续新增权限码时不会把管理员自己锁在门外
        return self.role_code == "admin" or code in self.perms


async def get_current_user(
    db: DbSession,
    cred: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> CurrentUser:
    if cred is None:
        raise BizException(ErrorCode.UNAUTHORIZED, "未登录或登录已过期", 401)

    payload = decode_token(cred.credentials, expected="access")
    user_id = int(payload["sub"])

    # 只查状态，不查角色：角色变更要走重新登录，这里查了反而会让矩阵改动"半生效"。
    # expert_group 与状态同查（同一行、零额外查询），用于二线按组隔离。
    row = (
        await db.execute(
            select(SysUser.status, SysUser.is_deleted, SysUser.expert_group).where(
                SysUser.id == user_id
            )
        )
    ).first()
    if row is None or row.is_deleted == 1:
        raise BizException(ErrorCode.USER_NOT_FOUND, "用户不存在或已删除", 401)
    if row.status != 1:
        raise BizException(ErrorCode.FORBIDDEN, "账号已停用，请联系管理员", 403)

    return CurrentUser(
        id=user_id,
        username=payload.get("username", ""),
        name=payload.get("name", ""),
        role_code=payload.get("role", ""),
        perms=frozenset(payload.get("perms") or ()),
        expert_group=row.expert_group,
    )


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require_permission(code: str):
    """路由级权限点：`Depends(require_permission("system:user"))`。

    返回的是依赖函数而非布尔值，权限不足在进入 handler 之前就被拦掉，
    避免"先查再判断漏写一个 if"的越权。
    """

    async def _checker(user: CurrentUserDep) -> CurrentUser:
        if not user.has(code):
            raise BizException(ErrorCode.FORBIDDEN, f"缺少权限：{code}", 403)
        return user

    return _checker


def require_any_permission(*codes: str):
    """满足任一权限码即可，用于"分派与处理"这种跨角色动作。

    二线工程师只有 ticket:review，没有 ticket:assign；但被指派到的工单必须能
    回复并提交复核。这里放行到 handler，具体归属由 Service 再校验，防止二线
    借 review 权限去改别人的单。
    """

    async def _checker(user: CurrentUserDep) -> CurrentUser:
        if not any(user.has(code) for code in codes):
            raise BizException(
                ErrorCode.FORBIDDEN, f"缺少权限：{' 或 '.join(codes)}", 403
            )
        return user

    return _checker
