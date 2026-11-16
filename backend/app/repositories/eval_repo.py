"""评估仓储（只构造语句，不 commit）。"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.eval import BizEvalCase, BizEvalRun


class EvalRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------ 用例
    def add_case(self, case: BizEvalCase) -> BizEvalCase:
        self.db.add(case)
        return case

    async def get_case(self, case_id: int) -> BizEvalCase | None:
        return (
            await self.db.scalars(
                select(BizEvalCase).where(BizEvalCase.id == case_id, BizEvalCase.is_deleted == 0)
            )
        ).first()

    async def list_cases(
        self,
        *,
        offset: int,
        limit: int,
        keyword: str | None,
        category: str | None,
        enabled: int | None,
    ) -> tuple[list[BizEvalCase], int]:
        conds: list[Any] = [BizEvalCase.is_deleted == 0]
        if keyword:
            conds.append(BizEvalCase.question.like(f"%{keyword}%"))
        if category:
            conds.append(BizEvalCase.category == category)
        if enabled is not None:
            conds.append(BizEvalCase.enabled == enabled)
        rows = (
            await self.db.scalars(
                select(BizEvalCase)
                .where(*conds)
                .order_by(BizEvalCase.id)
                .offset(offset)
                .limit(limit)
            )
        ).all()
        total = (
            await self.db.execute(select(func.count()).select_from(BizEvalCase).where(*conds))
        ).scalar_one()
        return list(rows), total

    async def cases_by_ids(self, ids: list[int]) -> list[BizEvalCase]:
        if not ids:
            return []
        rows = await self.db.scalars(
            select(BizEvalCase)
            .where(BizEvalCase.id.in_(ids), BizEvalCase.is_deleted == 0)
            .order_by(BizEvalCase.id)
        )
        return list(rows.all())

    async def enabled_cases(self) -> list[BizEvalCase]:
        rows = await self.db.scalars(
            select(BizEvalCase)
            .where(BizEvalCase.is_deleted == 0, BizEvalCase.enabled == 1)
            .order_by(BizEvalCase.id)
        )
        return list(rows.all())

    async def count_cases(self, enabled_only: bool = False) -> int:
        conds = [BizEvalCase.is_deleted == 0]
        if enabled_only:
            conds.append(BizEvalCase.enabled == 1)
        return (
            await self.db.execute(select(func.count()).select_from(BizEvalCase).where(*conds))
        ).scalar_one()

    # ------------------------------------------------------------------ 运行
    def add_run(self, run: BizEvalRun) -> BizEvalRun:
        self.db.add(run)
        return run

    async def get_run(self, run_id: int) -> BizEvalRun | None:
        return await self.db.get(BizEvalRun, run_id)

    async def latest_runs_by_case(self) -> dict[int, BizEvalRun]:
        """每个用例最近一条运行：一次子查询搞定，避免列表页 N+1。"""
        sub = select(func.max(BizEvalRun.id)).group_by(BizEvalRun.case_id)
        rows = await self.db.scalars(select(BizEvalRun).where(BizEvalRun.id.in_(sub)))
        return {r.case_id: r for r in rows}

    async def runs_by_name(self, run_name: str) -> list[BizEvalRun]:
        rows = await self.db.scalars(
            select(BizEvalRun).where(BizEvalRun.run_name == run_name).order_by(BizEvalRun.case_id)
        )
        return list(rows.all())

    async def recent_run_names(self, limit: int) -> list[str]:
        """最近若干批运行的名称（新的在前）。

        分两步取：先按 run_name 分组拿名称，再按名称取全量行。
        一步式"取最近 N 行再分组"会**截断最早那一批**——16 条只取到 2 条，
        汇总出来的命中率就是那 2 条的命中率，比没有数字更误导人。
        """
        rows = await self.db.execute(
            select(BizEvalRun.run_name, func.max(BizEvalRun.id).label("last_id"))
            .group_by(BizEvalRun.run_name)
            .order_by(func.max(BizEvalRun.id).desc())
            .limit(limit)
        )
        return [name for name, _ in rows.all()]

    async def runs_by_names(self, names: list[str]) -> list[BizEvalRun]:
        if not names:
            return []
        rows = await self.db.scalars(
            select(BizEvalRun).where(BizEvalRun.run_name.in_(names)).order_by(BizEvalRun.id)
        )
        return list(rows.all())

    async def has_run_name(self, run_name: str) -> bool:
        """运行名称是否已占用：同名两批会被汇总成一批，命中率就假了。"""
        total = (
            await self.db.execute(
                select(func.count()).select_from(BizEvalRun).where(BizEvalRun.run_name == run_name)
            )
        ).scalar_one()
        return total > 0

    async def latest_run_name(self) -> str | None:
        return (
            await self.db.execute(
                select(BizEvalRun.run_name).order_by(BizEvalRun.id.desc()).limit(1)
            )
        ).scalar_one_or_none()

    async def count_runs(self) -> int:
        """按"批次"计数：同一 run_name 的 N 条算一次运行。"""
        return (
            await self.db.execute(
                select(func.count(func.distinct(BizEvalRun.run_name))).select_from(BizEvalRun)
            )
        ).scalar_one()
