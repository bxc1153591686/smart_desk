"""问答评估（biz_eval_case / biz_eval_run）——对齐 ExamPilot 界面与 R-09 口径。

设计要点：
- 用例里的"最低来源要求"存成两个整数（min_chunks / min_docs），不存自然语言描述：
  评估要能自动判定"引用是否达标"，存"至少 2 个片段、1 份资料"这种描述没法算。
- 运行结果与用例分离：同一条用例可跑多次，比对趋势；删除用例不删历史运行（保留证据）。
"""

from sqlalchemy import (
    JSON,
    BigInteger,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class BizEvalCase(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "biz_eval_case"

    question: Mapped[str] = mapped_column(Text, comment="问题")
    expected_hit: Mapped[str | None] = mapped_column(
        Text, comment="预期检索到的资料概览/知识点举例"
    )
    min_chunks: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1", comment="最低来源片段数"
    )
    min_docs: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1", comment="最低来源资料数"
    )
    expected_doc: Mapped[str | None] = mapped_column(
        String(200),
        comment="预期首位命中的文档名（子串匹配）：用于「首位命中率」，不填则不参与统计",
    )
    category: Mapped[str | None] = mapped_column(String(50), comment="主题，便于分类统计命中率")
    enabled: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1", comment="1 启用 0 停用"
    )

    __table_args__ = (Index("ix_biz_eval_case_enabled_cat", "enabled", "category"),)


class BizEvalRun(Base, PkMixin, TimestampMixin):
    __tablename__ = "biz_eval_run"

    case_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="用例 id")
    run_name: Mapped[str] = mapped_column(String(64), comment="一次批量运行的名称")
    hit_chunks: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="命中片段数"
    )
    hit_docs: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="命中资料数"
    )
    answer: Mapped[str | None] = mapped_column(Text, comment="模型回答")
    citations: Mapped[list | None] = mapped_column(JSON, comment="引用列表：文档名/片段位置/分数")
    insufficient: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 判定为资料不足（未调用模型）；资料外用例靠它判通过",
    )
    grounded: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="1 回答带有效引用且未自称资料不足"
    )
    top1_hit: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 排序第一的片段来自预期文档；衡量排序质量（命中率饱和时才有区分度）",
    )
    top1_eval: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 本次运行计算了首位命中；0 表示用例当时没填预期文档（统计时应显示未测）",
    )
    top_k: Mapped[int | None] = mapped_column(
        SmallInteger, comment="本次运行使用的 K：换 K 结果不可比，必须随结果记录"
    )
    min_score: Mapped[float | None] = mapped_column(
        Numeric(4, 2), comment="本次运行使用的相似度阈值"
    )
    retrieval_mode: Mapped[str | None] = mapped_column(
        String(20),
        comment="本次运行使用的检索方式：vector / hybrid / hybrid_rerank；换方式结果不可比",
    )
    expand_query: Mapped[int] = mapped_column(
        SmallInteger,
        default=0,
        server_default="0",
        comment="1 本次运行启用了同义扩写（同一用例会多发 1 次改写 + N 次检索）",
    )
    manual_judge: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        server_default="pending",
        comment="pass 通过 / fail 不通过 / pending 待人工判定",
    )
    cost_ms: Mapped[int | None] = mapped_column(comment="耗时（毫秒）")
    model: Mapped[str | None] = mapped_column(String(64), comment="本次使用的模型")
    created_by: Mapped[int | None] = mapped_column(BigInteger)

    __table_args__ = (Index("ix_biz_eval_run_name_case", "run_name", "case_id"),)
