"""工单闭环 → FAQ 候选的自动编排（方案：同步落池 + 后台 Agent 精修）。

为什么拆两步：
- FAQ Agent 是 Plan & Execute 重链路（多轮 LLM + 工具），几秒到几十秒不等，还可能失败。
  塞进工单验收请求里会拖慢甚至拖垮关单——这是不可接受的。
- 所以关单时只做一次纯 DB 写（auto_from_closed_ticket）：把工单标题 + 二线回复摘要
  整理成"原始记录版"候选，保证"闭环即进池"，主管马上能看到。
- 再后台 fire-and-forget 跑 FAQ Agent，把它精修成"现象/排查/处理/验证"四段草稿。
  精修失败就保留原始版，绝不回写关单结果、绝不抛到请求链路。

红线：本模块只自动生成"候选(pending)"，不生成生效版本；生效仍需主管在候选页
点"复核生效"（FaqService.confirm），人工确认点不被绕过。
"""

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.models.ticket import BizTicket
from app.repositories.ticket_repo import TicketRepository
from app.services.faq_service import FaqService

logger = logging.getLogger(__name__)


def _system_user() -> CurrentUser:
    """后台任务没有 HTTP 用户，用一个最小系统身份跑工具（工具本身不校验 user）。"""
    return CurrentUser(
        id=0,
        username="system",
        name="系统",
        role_code="admin",
        perms=frozenset(),
    )


def _raw_content(title: str, reply: str) -> str:
    """原始记录版候选正文：不编造，只把二线回填如实分段。"""
    body = reply.strip() or "二线未填写处理记录，待补充。"
    return (
        "【现象】" + title + "\n"
        "【处理记录】" + body + "\n"
        "（本条由工单闭环自动生成，AI 正在整理为标准四段；如有不实请以工单事件为准。）"
    )


async def on_ticket_closed(db: AsyncSession, ticket: BizTicket, effective: bool) -> None:
    """工单验收时调用：有效关单则落候选并触发后台精修；无效退回则什么都不做。

    同步部分（落池）失败会被吞掉并记日志——FAQ 沉淀是附加价值，
    绝不能因为候选写失败而让报单人的验收请求失败。
    """
    if not effective:
        return
    try:
        repo = TicketRepository(db)
        replies = await repo.reply_summaries([ticket.id])
        events = await repo.faq_source_event_ids([ticket.id])
        source_ids = events.get(ticket.id, [])
        content = _raw_content(ticket.title, replies.get(ticket.id, ""))

        candidate_id = await FaqService(db).auto_from_closed_ticket(
            ticket_no=ticket.ticket_no,
            title=ticket.title,
            content=content,
            source_event_ids=source_ids,
        )
        if candidate_id is None:
            return  # 已存在同名候选：幂等跳过，不重复精修
    except Exception:  # noqa: BLE001 - 附加链路，任何失败都不能影响关单
        logger.warning("FAQ 闭环落池失败 ticket=%s", ticket.ticket_no, exc_info=True)
        return

    # 后台精修：fire-and-forget，用独立 session（请求 db 在响应后会关闭）。
    asyncio.create_task(
        _refine_background(candidate_id, ticket.ticket_no, ticket.title),
        name=f"faq-refine-{candidate_id}",
    )


async def _refine_background(candidate_id: int, ticket_no: str, title: str) -> None:
    """后台跑 FAQ Agent 精修草稿，成功则回写候选，失败保留原始版。"""
    from app.agents.runtime import AgentRuntime
    from app.core.deps import SessionLocal

    async with SessionLocal() as bg_db:
        try:
            question = (
                f"工单 {ticket_no} 已由报单员验收有效闭环，标题为「{title}」。"
                "请按你的工作流程用 ticket_query 取这张工单的二线回填内容与来源事件 id，"
                "整理成 FAQ 候选草稿并用 faq_propose 提交。"
            )
            result = await AgentRuntime(bg_db, _system_user()).run("faq_draft", question)
            if result.result_status != "success" or not result.drafts:
                logger.info(
                    "FAQ 后台精修未产出草稿 ticket=%s status=%s note=%s",
                    ticket_no,
                    result.result_status,
                    result.note,
                )
                return
            draft = result.drafts[0]
            new_title = str(draft.get("title") or "").strip()
            new_content = str(draft.get("content") or "").strip()
            if not new_title or not new_content:
                return
            updated = await FaqService(bg_db).refine_auto_draft(
                candidate_id, new_title, new_content
            )
            logger.info(
                "FAQ 后台精修完成 ticket=%s candidate=%s updated=%s",
                ticket_no,
                candidate_id,
                updated,
            )
        except Exception:  # noqa: BLE001 - 后台任务，异常到此为止
            logger.warning("FAQ 后台精修异常 ticket=%s", ticket_no, exc_info=True)
