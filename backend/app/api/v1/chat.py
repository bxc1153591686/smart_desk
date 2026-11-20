"""问答会话接口：会话管理 + 提问 + 模型清单。

权限只有一条 `kb:chat`：能查资料的人就能问，问答本身不分权限档位。
会话私有性不在权限码里，而在查询条件里（带 user_id），别人的会话一律 404。
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.exceptions import BizException
from app.core.response import ApiResponse, PageResult
from app.schemas.chat import (
    ChatAskIn,
    ChatAskOut,
    ChatHistoryOut,
    ChatModelOut,
    ChatSessionIn,
    ChatSessionOut,
)
from app.services.chat_service import ChatService
from app.utils.pagination import PageDep
from app.utils.request import client_ip

router = APIRouter(prefix="/chat", tags=["知识问答"])

CanChat = Annotated[CurrentUser, Depends(require_permission("kb:chat"))]


@router.get("/sessions", summary="我的会话列表")
async def list_sessions(
    db: DbSession, user: CanChat, page: PageDep
) -> ApiResponse[PageResult[ChatSessionOut]]:
    items, total = await ChatService(db).list_sessions(user, offset=page.offset, limit=page.limit)
    return ApiResponse.ok(page.wrap(items, total))


@router.post("/sessions", summary="新建会话")
async def create_session(
    db: DbSession, user: CanChat, data: ChatSessionIn
) -> ApiResponse[ChatSessionOut]:
    return ApiResponse.ok(await ChatService(db).create_session(user, data))


@router.patch("/sessions/{session_id}", summary="会话重命名")
async def rename_session(
    db: DbSession,
    user: CanChat,
    data: ChatSessionIn,
    session_id: Annotated[int, Path(ge=1)],
) -> ApiResponse[ChatSessionOut]:
    return ApiResponse.ok(await ChatService(db).rename(session_id, data, user))


@router.delete("/sessions/{session_id}", summary="删除会话")
async def delete_session(
    db: DbSession,
    user: CanChat,
    request: Request,
    session_id: Annotated[int, Path(ge=1)],
) -> ApiResponse[None]:
    await ChatService(db).delete(session_id, user, client_ip(request))
    return ApiResponse.ok(None, "会话已删除")


@router.get("/sessions/{session_id}/messages", summary="会话历史（刷新不丢）")
async def session_history(
    db: DbSession,
    user: CanChat,
    session_id: Annotated[int, Path(ge=1)],
    page: PageDep,
) -> ApiResponse[ChatHistoryOut]:
    session, items, total = await ChatService(db).history(
        session_id, user, offset=page.offset, limit=page.limit
    )
    return ApiResponse.ok(
        ChatHistoryOut(
            session=session,
            items=items,
            total=total,
            page=page.page,
            page_size=page.page_size,
        )
    )


@router.post("/ask", summary="提问（检索 → 带引用回答）")
async def ask(
    db: DbSession, user: CanChat, request: Request, data: ChatAskIn
) -> ApiResponse[ChatAskOut]:
    return ApiResponse.ok(await ChatService(db).ask(data, user, client_ip(request)))


@router.post("/ask/stream", summary="流式提问（SSE：delta → done / error）")
async def ask_stream(
    db: DbSession, user: CanChat, request: Request, data: ChatAskIn
) -> StreamingResponse:
    """SSE 流式问答：先推正文增量，最后推一次 done（含会话/消息/引用）。

    用队列把 Service 的回调转成事件流：Service 只管"有字就回调"，不关心传输方式。
    客户端断开时 generator 的 finally 取消后台任务；Service 的落库是单事务，
    取消只会让这次回答回滚，不会出现"问题在、回答不在"的半截状态。
    """
    queue: asyncio.Queue[dict | None] = asyncio.Queue()

    async def emit(event: dict) -> None:
        await queue.put(event)

    async def produce() -> None:
        try:

            async def push(text: str) -> None:
                await emit({"type": "delta", "text": text})

            out = await ChatService(db).ask(data, user, client_ip(request), on_delta=push)
            await emit({"type": "done", "data": jsonable_encoder(out)})
        except Exception as exc:
            msg = exc.msg if isinstance(exc, BizException) else "生成失败，请重试"
            await emit({"type": "error", "message": msg})
        finally:
            await queue.put(None)

    task = asyncio.create_task(produce())

    async def events() -> AsyncIterator[str]:
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/models", summary="可选模型（来自模型服务配置）")
async def models(db: DbSession, _: CanChat) -> ApiResponse[list[ChatModelOut]]:
    return ApiResponse.ok(await ChatService(db).models())
