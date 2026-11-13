"""数据字典（sys_dict）：专业组、工单状态、园区、FAQ 状态等枚举都走字典表。

为什么不用 MySQL ENUM：状态枚举后续要加值（比如新增"待客户确认"），
ALTER TABLE 改 ENUM 在千万级行上锁表风险高；字典表加一行即可，且前端下拉能动态取。
"""

from sqlalchemy import SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class SysDict(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "sys_dict"

    dict_type: Mapped[str] = mapped_column(
        String(50), index=True, comment="字典类型，如 ticket_group"
    )
    dict_key: Mapped[str] = mapped_column(String(50), comment="字典键")
    dict_value: Mapped[str] = mapped_column(String(100), comment="展示值")
    sort: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0", comment="排序")
    remark: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (UniqueConstraint("dict_type", "dict_key", name="uq_dict_type_key"),)
