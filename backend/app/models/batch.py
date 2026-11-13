"""同源工单批次（biz_ticket_batch）。

为什么需要这张表（而不是只在 biz_ticket 上留一个 batch_id 裸字段）：
B2 的验收口径有两条只能按批次算——「同源批量合并确认」和「批量场景下单均分派耗时」。
只有 batch_id 是个数字的话，算不出"这一批什么时候开的窗、合并了几单、谁确认的"，
也无法区分"系统建议合并"和"一线确认合并"。

合并不自动生效：status 从 candidate 变 confirmed 必须由人触发（人工确认点），
与 B2 红线「不自动执行、写操作留痕」一致。
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin

BATCH_STATUSES = ("candidate", "confirmed", "dismissed")


class BizTicketBatch(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "biz_ticket_batch"

    batch_no: Mapped[str] = mapped_column(
        String(32), unique=True, comment="业务侧生成 BT-yyyymmdd-序号，对外展示用"
    )
    source_sig: Mapped[str] = mapped_column(
        String(128),
        index=True,
        comment="归并指纹：组+园区+现象关键词的 hash，同指纹才允许进同一批",
    )
    group_code: Mapped[str] = mapped_column(String(32), index=True, comment="专业组编码（5 组）")
    campus: Mapped[str | None] = mapped_column(String(32), comment="园区；为空表示跨园区合并")
    window_start: Mapped[datetime] = mapped_column(DateTime, comment="合并时间窗起点")
    window_end: Mapped[datetime] = mapped_column(DateTime, comment="合并时间窗终点")
    ticket_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", comment="入批工单数，回填时按实际重算"
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="candidate",
        server_default="candidate",
        comment="candidate 待一线确认 / confirmed 已确认合并 / dismissed 已忽略",
    )
    confirmed_by: Mapped[int | None] = mapped_column(
        BigInteger, comment="确认人 id；candidate 状态下为空"
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime, comment="确认时间，批量单均耗时从窗口起点算到这里"
    )
    note: Mapped[str | None] = mapped_column(Text, comment="忽略原因或合并说明")

    __table_args__ = (
        CheckConstraint(
            "status IN ('candidate','confirmed','dismissed')",
            name="batch_status_enum",
        ),
        Index("ix_biz_ticket_batch_status_window", "status", "window_start"),
    )
