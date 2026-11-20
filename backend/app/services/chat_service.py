"""问答会话服务：会话管理 + 一次提问的完整事务。

## 一次提问写了几张表

`ai_chat_message` 两条（user / assistant）+ `ai_exec_record` 一条（模型、耗时、token、
result_status）+ `ai_chat_session` 一行更新（消息数、最后时间、标题）。四张表在同一个
事务里提交：刷新页面看到的会话与"刚才那轮回答"必须自洽，不能出现问句在、答句不在。

## 会话记忆的注入口径（设计 3.11）

- **会话内持续记忆**：只要还在同一会话里，之前问过的全部问答都注入；开新会话即清零，
  会话就是记忆的边界（不做跨会话记忆，那是另一个用户边界问题）。
- **只按长度兜底**：`memory_max_chars` 满了才从最早处截断，截掉的部分折成一句
  "此前讨论过：A；B"——让模型知道聊过，但不把早期结论当成本轮依据。
- **`memory_turns > 0`**：退回"最近 K 轮"，只用于演示对比或排查上下文过长。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.chat import AiChatMessage, AiChatSession, AiExecRecord
from app.models.model_config import AiModelConfig
from app.rag import conversation, memory, pipeline, rewrite
from app.rag.llm import LlmMessage
from app.rag.pipeline import RagAnswer
from app.repositories.chat_repo import ChatRepository
from app.schemas.chat import (
    ChatAskIn,
    ChatAskOut,
    ChatMessageOut,
    ChatModelOut,
    ChatSessionIn,
    ChatSessionOut,
)
from app.schemas.kb import KbSearchOut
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
    async def ask(
        self,
        data: ChatAskIn,
        user: CurrentUser,
        ip: str | None,
        on_delta: Callable[[str], Awaitable[None]] | None = None,
    ) -> ChatAskOut:
        """一次提问。

        `on_delta` 不为空时走流式生成：每段正文回调一次，但落库仍在本方法末尾一次性完成——
        消息表只增不改，流式只是"边算边显示"，不是"边写库"。非流式路径（评估/Agent/关闭流式的页面）
        保持原样，两者共用同一套检索、引用校验与执行记录口径。
        """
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

        # 会话状态类提问（"上一个问题是什么""我问过哪些问题"）：答案在历史里，不在知识库里。
        # 这类问题若走"检索 + 生成"，system 提示的"只依据参考资料"会和历史注入互相打架，
        # 实测会把更早的一轮答成"上一个问题"。所以直接短路：不检索、不调模型、不产出引用。
        meta = conversation.answer(question, history)

        search: KbSearchOut | None = None
        rewritten: str | None = None
        rewrite_note: str | None = None
        rag: RagAnswer
        if meta is not None:
            rag = meta
        else:
            # 多轮追问先消解指代：检索用改写后的独立问句，生成仍用原问句 + 历史。
            # 改写失败只降级（extra 为空），不能因此答不出——见 rag/rewrite 的约束。
            extra: list[str] = []
            if data.rewrite is not False and history:
                outcome = await rewrite.rewrite_followup(question, history, model=data.model)
                if outcome.applied:
                    rewritten = outcome.text
                    extra = [rewritten]
                else:
                    rewrite_note = outcome.note

            search = await KbService(self.db).search(
                question,
                top_k,
                None,
                mode=data.retrieval_mode,
                extra_queries=extra,
                graph=data.graph,
            )
            # 生效 FAQ 与知识库片段同池竞争：FAQ 是高精度短答案，不该被长文档淹没，
            # 也不该绕开同一道余弦阈值（search_faq 内部已按 RAG_MIN_SCORE 截断）。
            faq_hits = await search_faq(question, self.db, top_k)
            if faq_hits:
                search.hits = merge_faq_hits(search.hits, faq_hits, top_k)
            template = data.template or "standard"
            if on_delta is None:
                rag = await pipeline.answer(
                    question, search.hits, history=history, model=data.model, template=template
                )
            else:
                rag = RagAnswer(answer="")
                async for item in pipeline.answer_stream(
                    question, search.hits, history=history, model=data.model, template=template
                ):
                    if isinstance(item, str):
                        await on_delta(item)
                    else:
                        rag = item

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
            # 会话状态类提问没调模型：如实记 "-"，不能挂上默认模型冒充一次生成
            model="-" if meta else (rag.model or data.model or settings.llm_model),
            provider=rag.provider or ("-" if rag.insufficient else settings.llm_provider),
            query=question[:500],
            cost_ms=int((time.perf_counter() - started) * 1000),
            tool_calls=0,
            # 检索 + 生成两步：步数如实记，别为了好看写 1；有改写则多一步；会话回顾只有取历史一步
            steps=1 if meta else (1 if rag.insufficient else 2) + (1 if rewritten else 0),
            result_status=status,
            error_msg=rag.note,
            create_at=datetime.now(),
        )
        self.repo.add_exec(exec_rec)
        await self.db.flush()
        a_msg.exec_id = exec_rec.id

        session.message_count = (session.message_count or 0) + 2
        session.last_message_at = datetime.now()
        if not meta:
            session.model = rag.model or data.model or session.model
        session.agent_id = AGENT_ID
        if created or not session.title or session.title == "新会话":
            session.title = question[:_TITLE_LEN]

        await self.db.commit()
        await self.db.refresh(session)

        # 提示按"影响回答的先后"排：改写降级 → 生成侧的引用问题 → 检索侧的口径说明
        note = "；".join(x for x in (rewrite_note, rag.note, search.note if search else None) if x)
        note = note or None

        return ChatAskOut(
            session=self._session_out(session),
            question=self._message_out(q_msg),
            answer=self._message_out(a_msg, note=note, result_status=status),
            hits=[h.model_dump() for h in search.hits] if search else [],
            insufficient=rag.insufficient,
            grounded=rag.grounded,
            # 会话回顾不检索：用独立取值，页面显示"对话上下文"而不是随便一种检索方式
            retrieval_mode=search.mode if search else "conversation",
            rewritten_query=rewritten,
            queries=search.queries if search else [],
            modules=[m.model_dump() for m in search.modules] if search else [],
            graph_backend=search.graph_backend if search else "off",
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
        """整会话记忆：同一会话里问过的都带着，直到用户新建会话。

        只有两个出口会缩短它：`memory_turns > 0`（演示对比用）与 `memory_max_chars`
        （防上下文塞满）。被长度挤掉的最早那几轮折成一句"此前还讨论过…"，
        既不让模型以为没聊过，也不让旧结论顶替本轮检索到的资料。
        """
        rows = await self.repo.all_messages(session.id)
        kept, dropped = memory.build(
            rows, max_chars=settings.memory_max_chars, max_turns=settings.memory_turns
        )
        if not kept:
            return []

        out: list[LlmMessage] = []
        if dropped:
            joined = "；".join(q[:20] for q in dropped[-3:])
            out.append(
                {
                    "role": "system",
                    "content": f"本会话此前还讨论过：{joined}（更早的问答因篇幅省略）。"
                    "仅作上下文提示，本轮结论仍须以本轮参考资料为准。",
                }
            )
        out.extend(kept)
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
