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
        self,
        *,
        offset: int,
        limit: int,
        status: str | None,
        keyword: str | None,
        proposer_id: int | None = None,
    ) -> tuple[list[BizFaqCandidate], int]:
        conds: list[Any] = [BizFaqCandidate.is_deleted == 0]
        if status:
            conds.append(BizFaqCandidate.status == status)
        if keyword:
            like = f"%{keyword}%"
            conds.append(or_(BizFaqCandidate.title.like(like), BizFaqCandidate.content.like(like)))
        # 起草人（只有 faq:propose）只能看自己起草的候选，能追踪状态与驳回意见；
        # 主管（faq:confirm）proposer_id=None 看全部。
        if proposer_id is not None:
            conds.append(BizFaqCandidate.proposer_id == proposer_id)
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

    async def get_latest(self, doc_key: str) -> BizFaqVersion | None:
        """现行版本：同 doc_key 下 version_no 最大者。"""
        return (
            await self.db.scalars(
                _version_alive()
                .where(BizFaqVersion.doc_key == doc_key)
                .order_by(BizFaqVersion.version_no.desc())
                .limit(1)
            )
        ).first()

    async def all_current_versions(self) -> list[BizFaqVersion]:
        """所有条目的现行版本（问答召回用，无分页；演示库规模只有几十条）。"""
        sub = (
            select(
                BizFaqVersion.doc_key.label("dk"),
                func.max(BizFaqVersion.version_no).label("vno"),
            )
            .where(BizFaqVersion.is_deleted == 0)
            .group_by(BizFaqVersion.doc_key)
            .subquery()
        )
        rows = await self.db.scalars(
            select(BizFaqVersion)
            .where(
                BizFaqVersion.is_deleted == 0,
                BizFaqVersion.doc_key == sub.c.dk,
                BizFaqVersion.version_no == sub.c.vno,
            )
            .order_by(BizFaqVersion.effective_at.desc())
        )
        return list(rows.unique().all())

    async def offline(self, doc_key: str) -> int:
        """下架：软删一个条目的全部版本。保留历史行供审计，检索不再可见。"""
        from sqlalchemy import update  # noqa: PLC0415

        result = await self.db.execute(
            update(BizFaqVersion)
            .where(BizFaqVersion.doc_key == doc_key, BizFaqVersion.is_deleted == 0)
            .values(is_deleted=1)
        )
        return int(result.rowcount or 0)

    async def find_by_title(self, title: str) -> BizFaqVersion | None:
        """按现行版本标题精确查重（忽略大小写与首尾空白）。"""
        return (
            await self.db.scalars(
                _version_alive()
                .where(func.lower(func.trim(BizFaqVersion.title)) == title.strip().lower())
                .limit(1)
            )
        ).first()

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
            like = f"%{keyword}%"
            # 全文搜索：标题 + 正文（此前只搜标题，搜"共享盘"能中，搜正文里的具体步骤却搜不到）
            conds.append(or_(BizFaqVersion.title.like(like), BizFaqVersion.content.like(like)))
        stmt = select(BizFaqVersion).where(*conds).order_by(BizFaqVersion.effective_at.desc())
        rows = (await self.db.scalars(stmt.offset(offset).limit(limit))).unique().all()
        total = (
            await self.db.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        return list(rows), total
