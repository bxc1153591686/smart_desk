"""角色与权限（sys_role / sys_permission / sys_role_permission）。

设计要点：
- 权限码统一"模块.动作"（ticket:view / faq:approve），Agent 工具契约复用同一套码，
  这样"智能体调工具也遵守权限"不需要第二套映射表。
- 角色 is_builtin=1 时不允许删改（admin 全部权限），由 Service 层拦，不靠 DB。
"""

from sqlalchemy import BigInteger, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class SysRole(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "sys_role"

    code: Mapped[str] = mapped_column(
        String(50), unique=True, comment="admin/supervisor/frontline/secondline/viewer"
    )
    name: Mapped[str] = mapped_column(String(50), comment="角色名")
    is_builtin: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="1 内置角色不可删改"
    )
    remark: Mapped[str | None] = mapped_column(String(200))


class SysPermission(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "sys_permission"

    code: Mapped[str] = mapped_column(String(100), unique=True, comment="模块.动作，如 ticket:view")
    module: Mapped[str] = mapped_column(String(32), index=True, comment="所属模块")
    action: Mapped[str] = mapped_column(String(32), comment="动作")
    name: Mapped[str] = mapped_column(String(64), comment="中文名，权限矩阵展示用")


class SysRolePermission(Base, PkMixin, TimestampMixin):
    __tablename__ = "sys_role_permission"

    # 不单独建索引：uq_role_perm 的唯一索引以 role_id 为前缀
    role_id: Mapped[int] = mapped_column(BigInteger)
    permission_id: Mapped[int] = mapped_column(BigInteger, index=True)

    __table_args__ = (UniqueConstraint("role_id", "permission_id", name="uq_role_perm"),)
