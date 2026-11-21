"""运营周报仓储（只构造语句，不 commit）。"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report import BizWeeklyReport


class ReportRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def add(self, report: BizWeeklyReport) -> BizWeeklyReport:
        self.db.add(report)
        return report

    async def get(self, report_id: int) -> BizWeeklyReport | None:
        return await self.db.get(BizWeeklyReport, report_id)

    async def list(self, *, offset: int, limit: int) -> tuple[list[BizWeeklyReport], int]:
        rows = (
            (
                await self.db.execute(
                    select(BizWeeklyReport)
                    .order_by(BizWeeklyReport.create_at.desc(), BizWeeklyReport.id.desc())
                    .offset(offset)
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        total = (
            await self.db.execute(select(func.count()).select_from(BizWeeklyReport))
        ).scalar_one()
        return list(rows), total

    async def find_generating(
        self, days: int, created_after: datetime
    ) -> BizWeeklyReport | None:
        """同一窗口已有在跑的任务就复用，避免连点两次起两个模型请求。"""
        return (
            await self.db.execute(
                select(BizWeeklyReport)
                .where(
                    BizWeeklyReport.days == days,
                    BizWeeklyReport.status == "generating",
                    BizWeeklyReport.create_at >= created_after,
                )
                .order_by(BizWeeklyReport.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
