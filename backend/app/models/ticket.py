"""工单（biz_ticket）。

状态机（requirements.md 第 26 行）：待分派→已分派→处理中→已回复→待复核→已关闭，单向。
DB 层只做 CHECK 兜底（枚举合法），真正的"能不能从 A 到 B"由 Service 校验——
因为合法转移还依赖角色与 is_permission，这些信息 DB 拿不到。
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin

TICKET_STATUSES = (
    "pending", "assigned", "processing", "replied", "reviewing", "pending_confirm", "closed"
)


class BizTicket(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "biz_ticket"

    ticket_no: Mapped[str] = mapped_column(
        String(32), unique=True, comment="业务侧生成 TS-yyyymmdd-序号，不用自增主键对外"
    )
    title: Mapped[str] = mapped_column(String(200), comment="标题，常极短（'打印机'）")
    description: Mapped[str | None] = mapped_column(Text, comment="描述")
    reporter_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="提单人 id")
    reporter_campus: Mapped[str | None] = mapped_column(String(32), comment="提单园区")
    group_code: Mapped[str] = mapped_column(String(32), index=True, comment="专业组编码（5 组）")
    status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", comment="状态"
    )
    is_permission: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 权限类（账号/权限）强制二线，一线不可采纳自动推荐",
    )
    batch_id: Mapped[int | None] = mapped_column(
        BigInteger, index=True, comment="同源批量合并批次（可空）"
    )
    assignee_id: Mapped[int | None] = mapped_column(BigInteger, comment="当前处理人")
    # 1 = 曾被二线判错分退回。状态已回 pending，但保留标记让一线队列置顶红标，
    # 避免退回单和普通新单混淆（红线"一键改回"的可辨识性）。
    is_redirected: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 曾被二线判错分退回，一线队列红标",
    )
    # 1 = 曾被报单人验收判无效而退回二线重做。状态回 assigned、保留原处理人，
    # 但保留标记让二线一眼看到"这是用户打回的、按反馈重做"，避免和新分派的单混淆。
    is_returned: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 曾被报单人验收判无效退回二线重做",
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="关闭时间，算处理时长用")

    __table_args__ = (
        CheckConstraint(
            "status IN ("
            "'pending','assigned','processing','replied','reviewing','pending_confirm','closed'"
            ")",
            name="ticket_status_enum",
        ),
        Index("ix_biz_ticket_status_group", "status", "group_code"),
        Index("ix_biz_ticket_redirected", "is_redirected", "status"),
    )
