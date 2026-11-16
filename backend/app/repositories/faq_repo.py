"""FAQ 候选与版本仓储（只构造语句，不 commit）。"""

from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.faq import BizFaqCandidate, BizFaqVersion


def _candidate_alive() -> Select:
    return select(BizFaqCandidate).where(BizFaqCandidate.is_deleted == 0)


def _version_alive() -> Select:
    return select(BizFaqVersion).where(BizFaqVersion.is_deleted == 0)


class FaqRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------ 候选
    def add(self, candidate: BizFaqCandidate) -> BizFaqCandidate:
        self.db.add(candidate)
        return candidate

    async def get_candidate(self, candidate_id: int) -> BizFaqCandidate | None:
        return await self.db.get(BizFaqCandidate, candidate_id)

    async def list_candidates(
        self, *, offset: int, limit: int, status: str | None, keyword: str | None
    ) -> tuple[list[BizFaqCandidate], int]:
        conds: list[Any] = [BizFaqCandidate.is_deleted == 0]
        if status:
            conds.append(BizFaqCandidate.status == status)
        if keyword:
            like = f"%{keyword}%"
            conds.append(or_(BizFaqCandidate.title.like(like), BizFaqCandidate.content.like(like)))
        rows = (
            await self.db.scalars(
                select(BizFaqCandidate)
                .where(*conds)
                .order_by(BizFaqCandidate.create_at.desc(), BizFaqCandidate.id.desc())
                .offset(offset)
                .limit(limit)
            )
        ).all()
        total = (
            await self.db.execute(select(func.count()).select_from(BizFaqCandidate).where(*conds))
        ).scalar_one()
        return list(rows), total

    # ------------------------------------------------------------------ 版本
    def add_version(self, version: BizFaqVersion) -> BizFaqVersion:
        self.db.add(version)
        return version

    async def get_version(self, doc_key: str, version_no: int) -> BizFaqVersion | None:
        return (
            await self.db.scalars(
                _version_alive().where(
                    BizFaqVersion.doc_key == doc_key, BizFaqVersion.version_no == version_no
                )
            )
        ).first()

    async def latest_version_no(self, doc_key: str) -> int:
        no = (
            await self.db.execute(
                select(func.max(BizFaqVersion.version_no)).where(
                    BizFaqVersion.doc_key == doc_key, BizFaqVersion.is_deleted == 0
                )
            )
        ).scalar()
        return no or 0

    async def list_versions(self, doc_key: str) -> list[BizFaqVersion]:
        rows = await self.db.scalars(
            _version_alive()
            .where(BizFaqVersion.doc_key == doc_key)
            .order_by(BizFaqVersion.version_no.desc())
        )
        return list(rows.all())

    async def list_entries(
        self, *, offset: int, limit: int, keyword: str | None
    ) -> tuple[list[BizFaqVersion], int]:
        """版本库条目：每个 doc_key 取现行版本（version_no 最大）。"""
        sub = (
            select(
                BizFaqVersion.doc_key.label("dk"),
                func.max(BizFaqVersion.version_no).label("vno"),
            )
            .where(BizFaqVersion.is_deleted == 0)
            .group_by(BizFaqVersion.doc_key)
            .subquery()
        )
        conds: list[Any] = [
            BizFaqVersion.is_deleted == 0,
            BizFaqVersion.doc_key == sub.c.dk,
            BizFaqVersion.version_no == sub.c.vno,
        ]
        if keyword:
            conds.append(BizFaqVersion.title.like(f"%{keyword}%"))
        stmt = select(BizFaqVersion).where(*conds).order_by(BizFaqVersion.effective_at.desc())
        rows = (await self.db.scalars(stmt.offset(offset).limit(limit))).unique().all()
        total = (
            await self.db.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        return list(rows), total
