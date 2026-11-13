"""写操作留痕（sys_op_log）。

约定：审计记录与业务写操作在同一个事务里提交——分开提交会出现"日志有、业务失败"
的假审计，反过来"业务成功、日志丢失"则无法追责。
detail 里禁止放密码、token、完整姓名等敏感字段。
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.models.op_log import SysOpLog
from app.repositories.op_log_repo import OpLogRepository


async def record(
    db: AsyncSession,
    user: CurrentUser | None,
    *,
    module: str,
    action: str,
    target: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """只 add 不 commit：由调用方 Service 的 commit 一并落库。"""
    OpLogRepository(db).add(
        SysOpLog(
            user_id=user.id if user else None,
            username=user.username if user else None,
            module=module,
            action=action,
            target=target,
            detail=detail,
            ip=ip,
        )
    )
