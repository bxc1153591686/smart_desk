"""操作日志（sys_op_log）：页面写操作留痕，只增不改。

与 biz_ticket_event 的分工：本表记"谁在哪个页面点了什么"（审计用），
ticket_event 记"工单这个业务对象发生了什么"（业务用）。两者不可合并——
审计需要覆盖用户/角色/FAQ 等所有模块，业务事件只关心工单生命周期。
"""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin


class SysOpLog(Base, PkMixin):
    __tablename__ = "sys_op_log"

    user_id: Mapped[int | None] = mapped_column(BigInteger, comment="操作人 id")
    username: Mapped[str | None] = mapped_column(String(50), comment="操作人登录名快照")
    module: Mapped[str] = mapped_column(String(32), index=True, comment="模块")
    action: Mapped[str] = mapped_column(String(32), comment="动作")
    target: Mapped[str | None] = mapped_column(
        String(100), comment="对象标识，如 ticket:TS-20261113-0001"
    )
    detail: Mapped[dict | None] = mapped_column(JSON, comment="变更明细（不含敏感字段）")
    ip: Mapped[str | None] = mapped_column(String(45), comment="客户端 IP，兼容 IPv6")
    create_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="创建时间（只增不改）"
    )

    __table_args__ = (Index("ix_sys_op_log_user_time", "user_id", "create_at"),)
