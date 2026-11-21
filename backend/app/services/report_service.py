"""运营周报服务：同步落一条 generating，后台跑周报智能体，页面轮询详情。

为什么必须异步：前端 axios 超时 15 秒，而周报要跑「取数 → 归因 → 汇总 → 撰写 → 自检」，
其中两次模型调用，实测 20~40 秒。同步接口必然超时，用户看到的只会是"请求失败"。
沿用 FAQ 精修的既有做法：请求里只做一次 DB 写，随后 fire-and-forget，用独立 session。

红线：
- 报告只生成，不改任何工单状态（智能体侧也只声明了只读工具）。
- 失败不吞掉数据：模型挂了就写 fail + 受控文案，页面可重试；绝不留一条"生成中"挂死。
- 正文与底稿都落库，页面不再自己算数——两处各算一遍，口径迟早对不上。
"""

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.models.report import BizWeeklyReport
from app.repositories.report_repo import ReportRepository
from app.schemas.agent import AgentRunIn, AgentRunOut
from app.schemas.report import WeeklyReportOut
from app.services.agent_service import AgentService

logger = logging.getLogger(__name__)

# 同一窗口 5 分钟内已有在跑的任务就复用，避免连点两次起两个模型请求
_REUSE_WINDOW = timedelta(minutes=5)


class ReportService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = ReportRepository(db)

    # ------------------------------------------------------------------ 读
    async def list(
        self, *, offset: int, limit: int
    ) -> tuple[list[BizWeeklyReport], int]:
        return await self.repo.list(offset=offset, limit=limit)

    async def get(self, report_id: int) -> BizWeeklyReport | None:
        return await self.repo.get(report_id)

    # ------------------------------------------------------------------ 生成
    async def generate(self, days: int, user: CurrentUser) -> WeeklyReportOut:
        days = max(1, min(int(days), 90))
        now = datetime.now()

        running = await self.repo.find_generating(days, now - _REUSE_WINDOW)
        if running is not None:
            return self._out(running)

        report = BizWeeklyReport(
            days=days,
            period_start=(now - timedelta(days=days)).date(),
            period_end=now.date(),
            status="generating",
            generated_by=user.id,
            generated_by_name=user.name,
            create_at=now,
            update_at=now,
        )
        self.repo.add(report)
        await self.db.commit()
        await self.db.refresh(report)

        asyncio.create_task(
            self._run_background(report.id, days, user),
            name=f"weekly-report-{report.id}",
        )
        return self._out(report)

    async def _run_background(self, report_id: int, days: int, user: CurrentUser) -> None:
        from app.core.deps import SessionLocal

        async with SessionLocal() as bg_db:
            svc = ReportService(bg_db)
            try:
                out = await AgentService(bg_db).run(
                    "weekly",
                    AgentRunIn(question=f"出最近 {days} 天的运营周报", days=days),
                    user,
                    None,
                )
                await svc._finish(report_id, out)
            except Exception:  # noqa: BLE001 - 后台任务，异常到此为止
                logger.warning("周报生成异常 report=%s", report_id, exc_info=True)
                try:
                    await bg_db.rollback()
                    await svc._fail(report_id, "生成失败：模型服务不可用或超时，请稍后重试")
                except Exception:  # noqa: BLE001 - 连失败状态都写不进去，只能记日志
                    logger.warning("周报失败状态回写异常 report=%s", report_id, exc_info=True)

    async def _finish(self, report_id: int, out: AgentRunOut) -> None:
        report = await self.repo.get(report_id)
        if report is None:
            return
        content = (out.answer or "").strip()
        report.model = out.model or None
        report.cost_ms = out.cost_ms
        report.exec_id = out.exec_id
        report.update_at = datetime.now()
        if out.result_status == "fail" or not content:
            report.status = "fail"
            report.note = (out.note or "生成失败：模型未返回内容，请稍后重试")[:500]
        else:
            # need_input = 正文已出来但自检没过：保留正文，标黄让人复核
            report.status = "need_input" if out.result_status == "need_input" else "success"
            report.content = content
            report.findings = out.findings
            report.note = out.note[:500] if out.note else None
        await self.db.commit()
        logger.info(
            "周报生成结束 report=%s status=%s cost=%sms",
            report_id,
            report.status,
            out.cost_ms,
        )

    async def _fail(self, report_id: int, note: str) -> None:
        report = await self.repo.get(report_id)
        if report is None:
            return
        report.status = "fail"
        report.note = note[:500]
        report.update_at = datetime.now()
        await self.db.commit()

    @staticmethod
    def _out(report: BizWeeklyReport) -> WeeklyReportOut:
        return WeeklyReportOut(
            id=report.id,
            days=report.days,
            period_start=report.period_start,
            period_end=report.period_end,
            status=report.status,
            note=report.note,
            content=report.content,
            findings=report.findings,
            model=report.model,
            cost_ms=report.cost_ms,
            exec_id=report.exec_id,
            generated_by_name=report.generated_by_name,
            create_at=report.create_at,
        )
