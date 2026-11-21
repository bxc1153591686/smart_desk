"""运营周报（biz_weekly_report）：一次生成一条，只增不改。

为什么不复用 ai_exec_record：那张表只存执行骨架（模型 / 耗时 / span），既没有报告正文，
也没有指标底稿；把正文塞进 span JSON 会导致既查不了、也没法分页。两张表用 exec_id 关联——
运行台仍能看完整决策轨迹，周报页只看结果。

状态说明：
- generating：已落库、后台正在跑（页面轮询这个状态）
- success：生成完成且自检通过
- need_input：正文已生成，但自检发现数字对不上（保留正文，标黄，note 写原因）
- fail：模型失败 / 超时，content 为空，note 写受控文案
"""

from datetime import date
from typing import Any

from sqlalchemy import JSON, BigInteger, Date, Index, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, TimestampMixin


class BizWeeklyReport(Base, PkMixin, TimestampMixin):
    __tablename__ = "biz_weekly_report"

    days: Mapped[int] = mapped_column(SmallInteger, comment="统计窗口天数（页面只给 7 / 30）")
    period_start: Mapped[date] = mapped_column(Date, comment="窗口起（含），仅用于展示")
    period_end: Mapped[date] = mapped_column(Date, comment="窗口止（含），仅用于展示")

    status: Mapped[str] = mapped_column(
        String(20),
        default="generating",
        server_default="generating",
        comment="generating / success / need_input / fail",
    )
    content: Mapped[str | None] = mapped_column(Text, comment="报告正文（四段）")
    findings: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, comment="数据底稿：指标明细与疑似错分样本，页面据此渲染指标卡"
    )
    note: Mapped[str | None] = mapped_column(
        String(500), comment="自检未通过原因 / 失败原因（只存受控文案）"
    )

    model: Mapped[str | None] = mapped_column(String(64), comment="实际调用的模型")
    cost_ms: Mapped[int | None] = mapped_column(comment="生成耗时毫秒")
    exec_id: Mapped[int | None] = mapped_column(
        BigInteger, comment="关联 ai_exec_record.id，可跳运行台看 span"
    )

    generated_by: Mapped[int] = mapped_column(BigInteger, comment="发起人 id")
    generated_by_name: Mapped[str] = mapped_column(
        String(64), comment="发起人姓名快照（列表直接展示，不再关联查用户）"
    )

    __table_args__ = (Index("ix_biz_weekly_report_days_time", "days", "create_at"),)
