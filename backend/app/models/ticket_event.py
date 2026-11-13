"""工单事件（biz_ticket_event）：append-only，无 update_at / is_deleted。

为什么要独立一张事件表而不是在 ticket 上加字段：
B2 的对照实验要算"采纳后被确认有效的比例""转派次数""批量场景单均耗时"，
这些都必须按事件流回溯；只留最终状态的话，任何一次误改就永久失去过程数据。
"""

import json
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin


class BizTicketEvent(Base, PkMixin):
    __tablename__ = "biz_ticket_event"

    # 不单独建索引：(ticket_id, action) 复合索引已覆盖按工单查事件
    ticket_id: Mapped[int] = mapped_column(BigInteger, comment="工单 id")
    action: Mapped[str] = mapped_column(
        String(20),
        comment="recommend/adopt/reassign/reply/effectiveness/close/batch_merge",
    )
    operator_id: Mapped[int | None] = mapped_column(
        BigInteger, comment="操作人 id，Agent 触发时为 null"
    )
    operator_name: Mapped[str | None] = mapped_column(
        String(50), comment="操作人姓名快照（出参脱敏）"
    )
    summary: Mapped[str | None] = mapped_column(Text, comment="摘要：为什么改派 / 方案是什么")
    payload: Mapped[dict | None] = mapped_column(JSON, comment="结构化明细，如来源事件 ids")
    create_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="创建时间（只增不改）"
    )

    __table_args__ = (Index("ix_biz_ticket_event_ticket_action", "ticket_id", "action"),)


def dumps(payload: dict | None) -> str | None:
    """辅助：统一 JSON 序列化，避免各 Service 各写一份 ensure_ascii 设置。"""
    return None if payload is None else json.dumps(payload, ensure_ascii=False)
