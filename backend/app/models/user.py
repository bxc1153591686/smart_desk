"""用户（sys_user）。

设计要点：
- 密码只存 bcrypt 哈希（S3 接入 passlib 时写入），本表不存明文也不存可逆密文。
- name / employee_no 出参必须过 desensitize()（红线第 3 条），模型层不做脱敏——
  脱敏是出参边界的事，放在 Service→Schema 转换处，避免"库里存脱敏值"导致无法回溯。
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class SysUser(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "sys_user"

    username: Mapped[str] = mapped_column(String(50), unique=True, comment="登录名")
    name: Mapped[str] = mapped_column(String(50), comment="姓名，出参必须脱敏")
    employee_no: Mapped[str | None] = mapped_column(String(32), comment="工号，出参必须脱敏")
    password_hash: Mapped[str] = mapped_column(String(100), comment="bcrypt 哈希，禁止明文")
    # 不单独建索引：ix_sys_user_role_status 以 role_id 为前缀
    role_id: Mapped[int] = mapped_column(BigInteger, comment="角色 id")
    campus: Mapped[str | None] = mapped_column(String(32), comment="所属园区（3 个）")
    # 二线工程师负责的专业组编码（desk/network/app/account/hardware）；非二线为空。
    # 推荐器与错分回退下拉按此过滤，保证"每人只处理自己那类"。
    expert_group: Mapped[str | None] = mapped_column(String(32), comment="二线负责的专业组编码")
    status: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1", comment="1 启用 0 停用"
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, comment="最后登录时间")

    __table_args__ = (Index("ix_sys_user_role_status", "role_id", "status"),)
