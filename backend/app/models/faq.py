"""FAQ 候选与版本（biz_faq_candidate / biz_faq_version）。

为什么候选和版本分两张表：
候选是"待审的提议"（可能被驳回、可能被改），版本是"已生效的事实"（只增不减）。
合成一张表的话，"已生效内容被改"和"候选被改"无法区分，审计上说不清。

版本用 doc_key + version_no 联合唯一（db_schema 第 24 行）：
doc_key 是 FAQ 条目的稳定标识，跨版本不变；version_no 只增。这样"现行版本"= 同 doc_key
下 version_no 最大的那条，不再需要 is_current 字段去维护——避免出现两条同时生效的脏数据。
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class BizFaqCandidate(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "biz_faq_candidate"

    title: Mapped[str] = mapped_column(String(200), comment="候选标题")
    content: Mapped[str] = mapped_column(Text, comment="候选内容（Agent 起草，人工复核）")
    source_event_ids: Mapped[list | None] = mapped_column(
        JSON, comment="来源工单事件 id 列表，用于溯源"
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        server_default="pending",
        comment="pending 待复核 / approved 已生效 / rejected 已驳回",
    )
    proposer_id: Mapped[int | None] = mapped_column(BigInteger, comment="起草人（Agent 时 null）")
    reviewer_id: Mapped[int | None] = mapped_column(BigInteger, comment="复核人，必须人工")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, comment="复核时间")
    review_remark: Mapped[str | None] = mapped_column(String(500), comment="复核意见，含驳回原因")

    __table_args__ = (Index("ix_biz_faq_candidate_status_time", "status", "create_at"),)


class BizFaqVersion(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "biz_faq_version"

    # 不单独建索引：uq_faq_doc_version 的唯一索引以 doc_key 为前缀
    doc_key: Mapped[str] = mapped_column(String(64), comment="FAQ 条目稳定标识")
    version_no: Mapped[int] = mapped_column(SmallInteger, comment="版本号，只增不减")
    candidate_id: Mapped[int | None] = mapped_column(BigInteger, comment="来源候选 id")
    title: Mapped[str] = mapped_column(String(200), comment="标题快照")
    content: Mapped[str] = mapped_column(Text, comment="内容快照（冻结，不随候选改）")
    effective_at: Mapped[datetime | None] = mapped_column(DateTime, comment="生效时间")
    created_by: Mapped[int | None] = mapped_column(BigInteger, comment="生效操作人")

    __table_args__ = (UniqueConstraint("doc_key", "version_no", name="uq_faq_doc_version"),)
