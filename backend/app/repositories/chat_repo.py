"""会话仓储（只构造语句，不 commit）。"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat import AiChatMessage, AiChatSession, AiExecRecord


class ChatRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------ 会话
    def add_session(self, session: AiChatSession) -> AiChatSession:
        self.db.add(session)
        return session

    async def get_session(
        self, session_id: int, user_id: int | None = None
    ) -> AiChatSession | None:
        conds = [AiChatSession.id == session_id, AiChatSession.is_deleted == 0]
        if user_id is not None:
            # 会话是私有的：带上 user_id 条件，别人的会话一律当"不存在"（连 403 都不给）
            conds.append(AiChatSession.user_id == user_id)
        return (await self.db.scalars(select(AiChatSession).where(*conds))).first()

    async def list_sessions(
        self, user_id: int, *, offset: int, limit: int
    ) -> tuple[list[AiChatSession], int]:
        conds = [AiChatSession.user_id == user_id, AiChatSession.is_deleted == 0]
        rows = (
            await self.db.scalars(
                select(AiChatSession)
                .where(*conds)
                # last_message_at 可能为 null（刚建未提问），用 create_at 兜底排序
                .order_by(
                    func.coalesce(AiChatSession.last_message_at, AiChatSession.create_at).desc(),
                    AiChatSession.id.desc(),
                )
                .offset(offset)
                .limit(limit)
            )
        ).all()
        total = (
            await self.db.execute(select(func.count()).select_from(AiChatSession).where(*conds))
        ).scalar_one()
        return list(rows), total

    # ------------------------------------------------------------------ 消息
    def add_message(self, message: AiChatMessage) -> AiChatMessage:
        self.db.add(message)
        return message

    async def recent_messages(self, session_id: int, limit: int) -> list[AiChatMessage]:
        """最近 N 条，倒序取再反转：正序 + limit 会拿到会话开头那几条，不是"最近"。"""
        rows = (
            await self.db.scalars(
                select(AiChatMessage)
                .where(AiChatMessage.session_id == session_id)
                .order_by(AiChatMessage.id.desc())
                .limit(limit)
            )
        ).all()
        return list(reversed(rows))

    async def count_messages(self, session_id: int) -> int:
        return (
            await self.db.execute(
                select(func.count())
                .select_from(AiChatMessage)
                .where(AiChatMessage.session_id == session_id)
            )
        ).scalar_one()

    async def early_user_questions(self, session_id: int, limit: int = 3) -> list[str]:
        """最早的几条用户提问：用来生成"此前讨论过…"的一句话摘要。

        不取更早的完整问答：注入越早的历史越容易把上一轮的结论带进本轮，
        而摘要只需要告诉模型"这个话题聊过"，细节仍以本轮检索为准。
        """
        rows = await self.db.scalars(
            select(AiChatMessage.content)
            .where(AiChatMessage.session_id == session_id, AiChatMessage.role == "user")
            .order_by(AiChatMessage.id)
            .limit(limit)
        )
        return [r for r in rows.all() if r]

    async def list_messages(
        self, session_id: int, *, offset: int, limit: int
    ) -> tuple[list[AiChatMessage], int]:
        rows = (
            await self.db.scalars(
                select(AiChatMessage)
                .where(AiChatMessage.session_id == session_id)
                .order_by(AiChatMessage.id)
                .offset(offset)
                .limit(limit)
            )
        ).all()
        total = (
            await self.db.execute(
                select(func.count())
                .select_from(AiChatMessage)
                .where(AiChatMessage.session_id == session_id)
            )
        ).scalar_one()
        return list(rows), total

    # ------------------------------------------------------------------ 执行记录
    def add_exec(self, record: AiExecRecord) -> AiExecRecord:
        self.db.add(record)
        return record

    async def execs_by_ids(self, exec_ids: list[int]) -> dict[int, AiExecRecord]:
        if not exec_ids:
            return {}
        rows = await self.db.scalars(select(AiExecRecord).where(AiExecRecord.id.in_(exec_ids)))
        return {r.id: r for r in rows}

    # ------------------------------------------------------------------ 统计
    async def count_sessions(self, user_id: int | None = None) -> int:
        conds = [AiChatSession.is_deleted == 0]
        if user_id is not None:
            conds.append(AiChatSession.user_id == user_id)
        return (
            await self.db.execute(select(func.count()).select_from(AiChatSession).where(*conds))
        ).scalar_one()

    async def count_since(self, since: datetime) -> int:
        """用于问答页顶部的"近 24 小时提问数"，不含工具消息。"""
        return (
            await self.db.execute(
                select(func.count())
                .select_from(AiChatMessage)
                .where(AiChatMessage.role == "user", AiChatMessage.create_at >= since)
            )
        ).scalar_one()
