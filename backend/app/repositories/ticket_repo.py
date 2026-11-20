"""工单与批次数据访问。状态流转校验不在这里——它需要角色与 is_permission，属 Service。"""

from datetime import datetime, timedelta

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.batch import BizTicketBatch
from app.models.role import SysRole
from app.models.ticket import BizTicket
from app.models.ticket_event import BizTicketEvent
from app.models.user import SysUser


def _alive() -> Select:
    return select(BizTicket).where(BizTicket.is_deleted == 0)


class TicketRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, ticket_id: int) -> BizTicket | None:
        return (
            await self.db.execute(_alive().where(BizTicket.id == ticket_id))
        ).scalar_one_or_none()

    async def list_page(
        self,
        *,
        offset: int,
        limit: int,
        status: str | None = None,
        group_code: str | None = None,
        keyword: str | None = None,
        keywords: list[str] | None = None,
        is_permission: int | None = None,
        campus: str | None = None,
        batch_id: int | None = None,
        assignee_id: int | None = None,
        reporter_id: int | None = None,
        redirected: int | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> tuple[list[BizTicket], int]:
        conds = [BizTicket.is_deleted == 0]
        # 提单日期范围（按 create_at）：起止为 YYYY-MM-DD，半开区间
        # [date_from 00:00, date_to+1 00:00)，保证结束当天全天都算进来。
        if date_from:
            conds.append(BizTicket.create_at >= datetime.strptime(date_from, "%Y-%m-%d"))
        if date_to:
            next_day = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
            conds.append(BizTicket.create_at < next_day)
        if status:
            conds.append(BizTicket.status == status)
        if redirected is not None:
            conds.append(BizTicket.is_redirected == redirected)
        if assignee_id is not None:
            conds.append(BizTicket.assignee_id == assignee_id)
        if reporter_id is not None:
            conds.append(BizTicket.reporter_id == reporter_id)
        if group_code:
            conds.append(BizTicket.group_code == group_code)
        if is_permission is not None:
            conds.append(BizTicket.is_permission == is_permission)
        if campus:
            conds.append(BizTicket.reporter_campus == campus)
        if batch_id is not None:
            conds.append(BizTicket.batch_id == batch_id)
        if keyword:
            like = f"%{keyword}%"
            conds.append(or_(BizTicket.title.like(like), BizTicket.ticket_no.like(like)))
        # 多词 OR：智能体给出的关键词常是"打印机 脱机"这种组合，整串 LIKE 会 0 命中
        if keywords:
            likes = [f"%{w}%" for w in keywords]
            conds.append(
                or_(
                    *[BizTicket.title.like(x) for x in likes],
                    *[BizTicket.ticket_no.like(x) for x in likes],
                )
            )

        total = (
            await self.db.execute(select(func.count()).select_from(BizTicket).where(*conds))
        ).scalar_one()
        rows = (
            await self.db.execute(
                _alive()
                .where(*conds)
                # 一律按创建时间倒序：最新提交/最新变动的单排在最前，
                # 便于验证"刚建的工单一线立刻能看到"。同秒按 id 倒序兜底。
                .order_by(
                    BizTicket.create_at.desc(),
                    BizTicket.id.desc(),
                )
                .offset(offset)
                .limit(limit)
            )
        ).scalars()
        return list(rows), total

    async def next_no(self, prefix: str) -> str:
        """TS-yyyymmdd-0001：按当日最大序号 +1。

        并发下两个请求可能拿到同一个号，靠 ticket_no 唯一索引兜底，
        Service 捕获后重试一次即可（演示环境并发很低，不做号段预分配）。
        """
        stmt = (
            select(BizTicket.ticket_no)
            .where(BizTicket.ticket_no.like(f"{prefix}%"))
            .order_by(BizTicket.ticket_no.desc())
            .limit(1)
        )
        last = (await self.db.execute(stmt)).scalar_one_or_none()
        seq = int(last.rsplit("-", 1)[1]) + 1 if last else 1
        return f"{prefix}{seq:04d}"

    def add(self, ticket: BizTicket) -> BizTicket:
        self.db.add(ticket)
        return ticket

    async def find_duplicates(self, keys: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
        """按（标题, 描述）查已有工单号；批量一次查询，避免导入时逐行回表。

        用数据库小写归一，容忍大小写与首尾空白差异；描述为空也算 key 的一部分，
        避免把"打印卡纸"和"打印卡纸+换墨盒"误判为同一单。
        """
        if not keys:
            return {}
        titles = {k[0].strip() for k in keys}
        rows = (
            await self.db.execute(
                select(BizTicket.title, BizTicket.description, BizTicket.ticket_no).where(
                    BizTicket.is_deleted == 0,
                    func.lower(BizTicket.title).in_({t.lower() for t in titles}),
                )
            )
        ).all()
        existing: dict[tuple[str, str], str] = {}
        for title, desc, ticket_no in rows:
            key = ((title or "").strip().lower(), (desc or "").strip().lower())
            existing.setdefault(key, ticket_no)
        return {k: existing[k] for k in keys if k in existing}

    # ---------- 事件 ----------
    def add_event(self, event: BizTicketEvent) -> BizTicketEvent:
        self.db.add(event)
        return event

    async def list_events(self, ticket_id: int) -> list[BizTicketEvent]:
        stmt = (
            select(BizTicketEvent)
            .where(BizTicketEvent.ticket_id == ticket_id)
            .order_by(BizTicketEvent.id.asc())
        )
        return list((await self.db.execute(stmt)).scalars())

    async def reply_summaries(self, ticket_ids: list[int]) -> dict[int, str]:
        """取每张工单最后一次 reply 事件的内容，用于历史方案摘要。"""
        if not ticket_ids:
            return {}
        stmt = (
            select(BizTicketEvent.ticket_id, BizTicketEvent.summary)
            .where(BizTicketEvent.ticket_id.in_(ticket_ids), BizTicketEvent.action == "reply")
            .order_by(BizTicketEvent.id.desc())
        )
        result: dict[int, str] = {}
        for ticket_id, summary in (await self.db.execute(stmt)).all():
            if ticket_id not in result and summary:
                result[ticket_id] = summary
        return result

    async def faq_source_event_ids(self, ticket_ids: list[int]) -> dict[int, list[int]]:
        """取每张工单可作为 FAQ 溯源的事件 id（reply + 验收 confirm/effectiveness）。

        FAQ 草稿的 source_event_ids 必须来自这里，不能让模型凭空编——
        ticket_query 只返回摘要时模型拿不到事件 id，只能留空，候选页就显示"0 条"。
        """
        if not ticket_ids:
            return {}
        stmt = (
            select(BizTicketEvent.ticket_id, BizTicketEvent.id)
            .where(
                BizTicketEvent.ticket_id.in_(ticket_ids),
                BizTicketEvent.action.in_(("reply", "confirm", "effectiveness", "close")),
            )
            .order_by(BizTicketEvent.id.asc())
        )
        result: dict[int, list[int]] = {}
        for ticket_id, event_id in (await self.db.execute(stmt)).all():
            result.setdefault(ticket_id, []).append(event_id)
        return result

    # ---------- 历史方案 ----------
    async def closed_history(
        self, *, group_code: str, keywords: list[str], exclude_id: int, limit: int = 3
    ) -> list[BizTicket]:
        conds = [
            BizTicket.is_deleted == 0,
            BizTicket.group_code == group_code,
            BizTicket.status == "closed",
            BizTicket.id != exclude_id,
        ]
        if keywords:
            conds.append(or_(*[BizTicket.title.like(f"%{kw}%") for kw in keywords[:4]]))
        stmt = (
            select(BizTicket)
            .where(*conds)
            # 最近的先给：历史方案的价值随时间衰减
            .order_by(BizTicket.closed_at.desc(), BizTicket.id.desc())
            .limit(limit)
        )
        return list((await self.db.execute(stmt)).scalars())

    # ---------- 统计 ----------
    async def count_by_status(self, status: str) -> int:
        stmt = (
            select(func.count())
            .select_from(BizTicket)
            .where(BizTicket.is_deleted == 0, BizTicket.status == status)
        )
        return (await self.db.execute(stmt)).scalar_one()

    async def count_permission_pending(self) -> int:
        stmt = (
            select(func.count())
            .select_from(BizTicket)
            .where(
                BizTicket.is_deleted == 0,
                BizTicket.status == "pending",
                BizTicket.is_permission == 1,
            )
        )
        return (await self.db.execute(stmt)).scalar_one()

    # ---------- 批次 ----------
    def add_batch(self, batch: BizTicketBatch) -> BizTicketBatch:
        self.db.add(batch)
        return batch

    async def get_batch(self, batch_id: int) -> BizTicketBatch | None:
        stmt = select(BizTicketBatch).where(
            BizTicketBatch.id == batch_id, BizTicketBatch.is_deleted == 0
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def find_batch_by_sig(self, sig: str) -> BizTicketBatch | None:
        stmt = (
            select(BizTicketBatch)
            .where(
                BizTicketBatch.source_sig == sig,
                BizTicketBatch.status == "candidate",
                BizTicketBatch.is_deleted == 0,
            )
            .limit(1)
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_batches(self, *, status: str | None, limit: int = 20) -> list[BizTicketBatch]:
        stmt = select(BizTicketBatch).where(BizTicketBatch.is_deleted == 0)
        if status:
            stmt = stmt.where(BizTicketBatch.status == status)
        stmt = stmt.order_by(BizTicketBatch.window_start.desc()).limit(limit)
        return list((await self.db.execute(stmt)).scalars())

    async def count_batches(self, status: str) -> int:
        stmt = (
            select(func.count())
            .select_from(BizTicketBatch)
            .where(BizTicketBatch.status == status, BizTicketBatch.is_deleted == 0)
        )
        return (await self.db.execute(stmt)).scalar_one()

    async def tickets_of_batch(self, batch_id: int) -> list[BizTicket]:
        stmt = select(BizTicket).where(BizTicket.batch_id == batch_id, BizTicket.is_deleted == 0)
        return list((await self.db.execute(stmt)).scalars())

    async def pending_without_batch(self) -> list[BizTicket]:
        stmt = select(BizTicket).where(
            BizTicket.is_deleted == 0,
            BizTicket.status == "pending",
            BizTicket.batch_id.is_(None),
        )
        return list((await self.db.execute(stmt)).scalars())

    async def next_batch_no(self, prefix: str) -> str:
        stmt = (
            select(BizTicketBatch.batch_no)
            .where(BizTicketBatch.batch_no.like(f"{prefix}%"))
            .order_by(BizTicketBatch.batch_no.desc())
            .limit(1)
        )
        last = (await self.db.execute(stmt)).scalar_one_or_none()
        seq = int(last.rsplit("-", 1)[1]) + 1 if last else 1
        return f"{prefix}{seq:04d}"

    def touch(self, ticket: BizTicket, *, status: str | None = None) -> None:
        """状态流转的唯一写入口：只改 status/closed_at，业务字段由调用点显式赋值。"""
        if status is not None:
            ticket.status = status
            if status == "closed":
                ticket.closed_at = datetime.now()

    async def list_assignees(
        self, role_codes: list[str], group_code: str | None = None
    ) -> list[tuple[SysUser, SysRole]]:
        """可指派人员：分派台要选处理人，但不该为了这个给一线开 system:user 权限。

        group_code 传入时按 expert_group 过滤：分派台选二线只显示对应专业组的人，
        保证"一类一个专家"，从源头减少指派错人。
        """
        conds = [
            SysUser.is_deleted == 0,
            SysUser.status == 1,
            SysRole.code.in_(role_codes),
        ]
        if group_code:
            conds.append(SysUser.expert_group == group_code)
        stmt = (
            select(SysUser, SysRole)
            .join(SysRole, SysRole.id == SysUser.role_id)
            .where(*conds)
            .order_by(SysRole.id, SysUser.id)
        )
        return [(row[0], row[1]) for row in (await self.db.execute(stmt)).all()]
