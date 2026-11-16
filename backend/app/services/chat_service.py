"""问答会话服务：会话管理 + 一次提问的完整事务。

## 一次提问写了几张表

`ai_chat_message` 两条（user / assistant）+ `ai_exec_record` 一条（模型、耗时、token、
result_status）+ `ai_chat_session` 一行更新（消息数、最后时间、标题）。四张表在同一个
事务里提交：刷新页面看到的会话与"刚才那轮回答"必须自洽，不能出现问句在、答句不在。

## 会话记忆的注入口径（设计 3.11）

- 最近 `memory_turns` 轮：全文注入，保留指代（"那 VPN 呢"这类问题必须靠上文才答得对）；
- 更早轮次：只注入一句"此前讨论过：A；B"，不注入完整问答——早期结论容易被当成本轮依据，
  而本轮该依据的是新检索到的资料；
- 新建会话即清零，不做跨会话记忆：会话就是用户的隔离边界。
"""

from __future__ import annotations

import logging
import time
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.chat import AiChatMessage, AiChatSession, AiExecRecord
from app.models.model_config import AiModelConfig
from app.rag import pipeline, rewrite
from app.rag.llm import LlmMessage
from app.repositories.chat_repo import ChatRepository
from app.schemas.chat import (
    ChatAskIn,
    ChatAskOut,
    ChatMessageOut,
    ChatModelOut,
    ChatSessionIn,
    ChatSessionOut,
)
from app.services import op_log_service
from app.services.faq_search import merge_faq_hits, search_faq
from app.services.kb_service import KbService

logger = logging.getLogger(__name__)

AGENT_ID = "rag_qa"
_TITLE_LEN = 30


class ChatService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = ChatRepository(db)

    # ------------------------------------------------------------------ 会话
    async def list_sessions(
        self, user: CurrentUser, *, offset: int, limit: int
    ) -> tuple[list[ChatSessionOut], int]:
        rows, total = await self.repo.list_sessions(user.id, offset=offset, limit=limit)
        return [self._session_out(r) for r in rows], total

    async def create_session(self, user: CurrentUser, data: ChatSessionIn) -> ChatSessionOut:
        now = datetime.now()
        session = AiChatSession(
            user_id=user.id,
            title=data.title or "新会话",
            agent_id=AGENT_ID,
            model=settings.llm_model,
            message_count=0,
            last_message_at=None,
            create_at=now,
            update_at=now,
        )
        self.repo.add_session(session)
        await self.db.commit()
        await self.db.refresh(session)
        return self._session_out(session)

    async def rename(
        self, session_id: int, data: ChatSessionIn, user: CurrentUser
    ) -> ChatSessionOut:
        session = await self._require(session_id, user)
        if data.title:
            session.title = data.title.strip()[:_TITLE_LEN] or session.title
        await self.db.commit()
        await self.db.refresh(session)
        return self._session_out(session)

    async def delete(self, session_id: int, user: CurrentUser, ip: str | None) -> None:
        session = await self._require(session_id, user)
        # 软删会话、保留消息：会话是用户视角的"删掉"，消息仍是审计证据（不提供删除接口）
        session.is_deleted = 1
        await op_log_service.record(
            self.db,
            user,
            module="chat",
            action="delete_session",
            target=f"session:{session.id}",
            detail={"title": session.title, "messages": session.message_count},
            ip=ip,
        )
        await self.db.commit()

    async def history(
        self, session_id: int, user: CurrentUser, *, offset: int, limit: int
    ) -> tuple[ChatSessionOut, list[ChatMessageOut], int]:
        session = await self._require(session_id, user)
        rows, total = await self.repo.list_messages(session_id, offset=offset, limit=limit)
        return self._session_out(session), await self._messages_out(rows), total

    # ------------------------------------------------------------------ 提问
    async def ask(self, data: ChatAskIn, user: CurrentUser, ip: str | None) -> ChatAskOut:
        started = time.perf_counter()
        question = data.question.strip()
        now = datetime.now()

        if data.session_id:
            session = await self._require(data.session_id, user)
            created = False
        else:
            session = AiChatSession(
                user_id=user.id,
                title=question[:_TITLE_LEN],
                agent_id=AGENT_ID,
                model=data.model or settings.llm_model,
                message_count=0,
                create_at=now,
                update_at=now,
            )
            self.repo.add_session(session)
            await self.db.flush()
            created = True

        # 历史必须在本轮消息入库之前取，否则会把当前问题当成"上文"再喂一遍
        history = await self._build_history(session)

        q_msg = AiChatMessage(session_id=session.id, role="user", content=question, create_at=now)
        self.repo.add_message(q_msg)
        await self.db.flush()

        top_k = data.top_k or settings.rag_top_k

        # 多轮追问先消解指代：检索用改写后的独立问句，生成仍用原问句 + 历史。
        # 改写失败只降级（extra 为空），不能因此答不出——见 rag/rewrite 的约束。
        extra: list[str] = []
        rewritten: str | None = None
        rewrite_note: str | None = None
        if data.rewrite is not False and history:
            outcome = await rewrite.rewrite_followup(question, history, model=data.model)
            if outcome.applied:
                rewritten = outcome.text
                extra = [rewritten]
            else:
                rewrite_note = outcome.note

        search = await KbService(self.db).search(
            question, top_k, None, mode=data.retrieval_mode, extra_queries=extra
        )
        # 生效 FAQ 与知识库片段同池竞争：FAQ 是高精度短答案，不该被长文档淹没，
        # 也不该绕开同一道余弦阈值（search_faq 内部已按 RAG_MIN_SCORE 截断）。
        faq_hits = await search_faq(question, self.db, top_k)
        if faq_hits:
            search.hits = merge_faq_hits(search.hits, faq_hits, top_k)
        rag = await pipeline.answer(question, search.hits, history=history, model=data.model)

        a_msg = AiChatMessage(
            session_id=session.id,
            role="assistant",
            content=rag.answer,
            citations=[c.to_dict() for c in rag.citations] or None,
            token_in=rag.token_in,
            token_out=rag.token_out,
            create_at=datetime.now(),
        )
        self.repo.add_message(a_msg)
        await self.db.flush()

        status = "need_input" if rag.insufficient else ("success" if rag.answer else "fail")
        exec_rec = AiExecRecord(
            agent_id=AGENT_ID,
            session_id=session.id,
            message_id=a_msg.id,
            model=rag.model or data.model or settings.llm_model,
            provider=rag.provider or ("-" if rag.insufficient else settings.llm_provider),
            query=question[:500],
            cost_ms=int((time.perf_counter() - started) * 1000),
            tool_calls=0,
            # 检索 + 生成两步：步数如实记，别为了好看写 1；有改写则多一步
            steps=(1 if rag.insufficient else 2) + (1 if rewritten else 0),
            result_status=status,
            error_msg=rag.note,
            create_at=datetime.now(),
        )
        self.repo.add_exec(exec_rec)
        await self.db.flush()
        a_msg.exec_id = exec_rec.id

        session.message_count = (session.message_count or 0) + 2
        session.last_message_at = datetime.now()
        session.model = rag.model or data.model or session.model
        session.agent_id = AGENT_ID
        if created or not session.title or session.title == "新会话":
            session.title = question[:_TITLE_LEN]

        await self.db.commit()
        await self.db.refresh(session)

        # 提示按"影响回答的先后"排：改写降级 → 生成侧的引用问题 → 检索侧的口径说明
        note = "；".join(x for x in (rewrite_note, rag.note, search.note) if x) or None

        return ChatAskOut(
            session=self._session_out(session),
            question=self._message_out(q_msg),
            answer=self._message_out(a_msg, note=note, result_status=status),
            hits=[h.model_dump() for h in search.hits],
            insufficient=rag.insufficient,
            grounded=rag.grounded,
            retrieval_mode=search.mode,
            rewritten_query=rewritten,
            queries=search.queries,
            note=note,
            took_ms=int((time.perf_counter() - started) * 1000),
            model=session.model,
        )

    # ------------------------------------------------------------------ 模型清单
    async def models(self) -> list[ChatModelOut]:
        rows = (
            await self.db.scalars(
                select(AiModelConfig)
                .where(AiModelConfig.enabled == 1, AiModelConfig.is_deleted == 0)
                .order_by(AiModelConfig.is_default.desc(), AiModelConfig.id)
            )
        ).all()
        if not rows:
            # 没配过就退回 .env 的默认模型：前端选择器永远至少有一项可选
            return [
                ChatModelOut(
                    model_name=settings.llm_model,
                    display_name=settings.llm_model,
                    provider=settings.llm_provider,
                    is_default=1,
                )
            ]
        return [
            ChatModelOut(
                model_name=r.model_name,
                display_name=r.display_name,
                provider=r.provider,
                is_default=r.is_default,
            )
            for r in rows
        ]

    # ------------------------------------------------------------------ 内部
    async def _build_history(self, session: AiChatSession) -> list[LlmMessage]:
        limit = settings.memory_turns * 2
        recent = await self.repo.recent_messages(session.id, limit)
        if not recent:
            return []

        out: list[LlmMessage] = []
        total = await self.repo.count_messages(session.id)
        if total > len(recent):
            early = await self.repo.early_user_questions(session.id, 3)
            if early:
                joined = "；".join(q[:20] for q in early)
                out.append(
                    {
                        "role": "system",
                        "content": f"本会话此前还讨论过：{joined}。仅作上下文提示，"
                        "本轮结论仍须以本轮参考资料为准。",
                    }
                )
        for m in recent:
            if m.role in ("user", "assistant") and m.content:
                out.append({"role": m.role, "content": m.content})
        return out

    async def _messages_out(self, rows: list[AiChatMessage]) -> list[ChatMessageOut]:
        # 一次性取执行记录：逐条查会是 N+1，历史页 20 条就是 20 次往返
        execs = await self.repo.execs_by_ids([m.exec_id for m in rows if m.exec_id])
        out: list[ChatMessageOut] = []
        for m in rows:
            rec = execs.get(m.exec_id or 0)
            out.append(
                self._message_out(
                    m,
                    note=rec.error_msg if rec else None,
                    result_status=rec.result_status if rec else None,
                )
            )
        return out

    async def _require(self, session_id: int, user: CurrentUser) -> AiChatSession:
        session = await self.repo.get_session(session_id, user.id)
        if session is None:
            raise BizException(ErrorCode.CHAT_SESSION_NOT_FOUND, "会话不存在或已删除", 404)
        return session

    @staticmethod
    def _session_out(s: AiChatSession) -> ChatSessionOut:
        return ChatSessionOut(
            id=s.id,
            title=s.title,
            agent_id=s.agent_id,
            model=s.model,
            message_count=s.message_count,
            last_message_at=s.last_message_at,
            create_at=s.create_at,
        )

    @staticmethod
    def _message_out(
        m: AiChatMessage, *, note: str | None = None, result_status: str | None = None
    ) -> ChatMessageOut:
        return ChatMessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            citations=m.citations,
            note=note,
            result_status=result_status,
            exec_id=m.exec_id,
            token_in=m.token_in,
            token_out=m.token_out,
            create_at=m.create_at,
        )
