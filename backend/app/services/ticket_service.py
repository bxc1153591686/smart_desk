"""工单业务：状态机、分派建议、采纳/改派、二线复核、同源批次。

红线落点（每一条都能在方法里指出来）：
- 不自动执行账号/权限变更 → 本模块没有任何"改权限"的动作，权限类单只允许转二线与关闭；
- 权限类单强制二线 → `adopt()` 里对 is_permission=1 的工单校验处理人角色必须是 secondline，
  且一线角色不能采纳自动推荐结果；
- 不自动判定已解决 → 二线只负责处理与回复，是否真的解决由报单人在 confirm() 里
  验收：有效才关单，无效带反馈退回原处理人（不改派），归属硬校验 reporter_id；
- 合并不自动生效 → 扫描只产出 candidate 批次，`confirm_batch()` 由人确认后才 confirmed。
"""

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tracing import AgentTrace, trace_url
from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.batch import BizTicketBatch
from app.models.ticket import BizTicket
from app.models.ticket_event import BizTicketEvent
from app.rag import pipeline
from app.repositories.dict_repo import DictRepository
from app.repositories.role_repo import RoleRepository
from app.repositories.ticket_repo import TicketRepository
from app.repositories.user_repo import UserRepository
from app.schemas.ticket import (
    AdoptIn,
    AssigneeOut,
    BatchConfirmIn,
    BatchOut,
    CandidateOut,
    EffectivenessIn,
    RecommendOut,
    RedirectIn,
    ReplyIn,
    ReplySuggestionOut,
    TicketBrief,
    TicketCreateIn,
    TicketDetailOut,
    TicketEventOut,
    TicketOut,
    TicketStatsOut,
    TicketUpdateIn,
)
from app.services import op_log_service, ticket_rules
from app.services.faq_search import merge_faq_hits, search_faq
from app.services.kb_service import KbService
from app.services.ticket_rules import GROUP_LABEL, Recommendation
from app.utils.desensitize import mask_name

if TYPE_CHECKING:
    from app.schemas.ticket import TicketImportCheckResult, TicketImportResult

STATUS_LABEL = {
    "pending": "待分派",
    "assigned": "已分派",
    "processing": "处理中",
    "replied": "已回复",
    "reviewing": "待复核",
    "pending_confirm": "待报单人确认",
    "closed": "已关闭",
}

SECOND_LINE_ROLE = "secondline"
FRONTLINE_ROLE = "frontline"
REPORTER_ROLE = "reporter"
ADMIN_ROLE = "admin"

logger = logging.getLogger(__name__)


class TicketService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = TicketRepository(db)
        self.users = UserRepository(db)
        self.roles = RoleRepository(db)
        self.dicts = DictRepository(db)

    # ------------------------------------------------------------------ 出参转换
    async def _group_map(self) -> dict[str, str]:
        return {d.dict_key: d.dict_value for d in await self.dicts.list_by_type("ticket_group")}

    async def _names(self, tickets: list[BizTicket]) -> dict[int, str]:
        ids: list[int] = []
        for t in tickets:
            ids.extend([i for i in (t.reporter_id, t.assignee_id) if i])
        return await self.users.names_by_ids(ids)

    def _to_out(self, t: BizTicket, groups: dict[str, str], names: dict[int, str]) -> TicketOut:
        return TicketOut(
            id=t.id,
            ticket_no=t.ticket_no,
            title=t.title,
            description=t.description,
            group_code=t.group_code,
            group_name=groups.get(t.group_code, GROUP_LABEL.get(t.group_code, t.group_code)),
            status=t.status,
            is_permission=t.is_permission,
            is_redirected=t.is_redirected,
            is_returned=t.is_returned,
            batch_id=t.batch_id,
            assignee_id=t.assignee_id,
            assignee_name=mask_name(names.get(t.assignee_id)) if t.assignee_id else None,
            reporter_id=t.reporter_id,
            reporter_name=mask_name(names.get(t.reporter_id)) if t.reporter_id else None,
            reporter_campus=t.reporter_campus,
            create_at=t.create_at,
            closed_at=t.closed_at,
        )

    # ------------------------------------------------------------------ 查询
    async def list_tickets(
        self, *, offset: int, limit: int, viewer: CurrentUser | None = None, **filters
    ) -> tuple[list[TicketOut], int]:
        # 按角色强制隔离：二线锁自己的专业组，报单人只看自己提的单。
        # 都在服务端覆盖前端传参，避免改个查询参数就能看别人的单。
        if viewer is not None and viewer.role_code == SECOND_LINE_ROLE and viewer.expert_group:
            filters["group_code"] = viewer.expert_group
        if viewer is not None and viewer.role_code == REPORTER_ROLE:
            filters["reporter_id"] = viewer.id
        rows, total = await self.repo.list_page(offset=offset, limit=limit, **filters)
        groups = await self._group_map()
        names = await self._names(rows)
        return [self._to_out(t, groups, names) for t in rows], total

    async def get_ticket(self, ticket_id: int) -> TicketDetailOut:
        ticket = await self._require(ticket_id)
        groups = await self._group_map()
        names = await self._names([ticket])
        events = await self.repo.list_events(ticket_id)
        # 事件里的操作人姓名同样要脱敏：这里用姓名快照，不再回查用户表
        event_out = [
            TicketEventOut(
                id=e.id,
                action=e.action,
                operator_name=mask_name(e.operator_name) if e.operator_name else None,
                summary=e.summary,
                payload=e.payload,
                create_at=e.create_at,
            )
            for e in events
        ]
        base = self._to_out(ticket, groups, names)
        return TicketDetailOut(**base.model_dump(), events=event_out)

    async def stats(self) -> TicketStatsOut:
        return TicketStatsOut(
            pending=await self.repo.count_by_status("pending"),
            permission_pending=await self.repo.count_permission_pending(),
            candidate_batches=await self.repo.count_batches("candidate"),
            reviewing=await self.repo.count_by_status("pending_confirm"),
        )

    async def assignees(
        self, role_code: str | None, group_code: str | None = None
    ) -> list[AssigneeOut]:
        codes = [role_code] if role_code else [SECOND_LINE_ROLE, "supervisor", FRONTLINE_ROLE]
        rows = await self.repo.list_assignees(codes, group_code=group_code)
        # 姓名脱敏：分派台只需要区分"派给谁"，不需要看到完整姓名
        return [
            AssigneeOut(
                id=u.id,
                name=mask_name(u.name) or u.username,
                role_code=r.code,
                role_name=r.name,
                expert_group=u.expert_group,
            )
            for u, r in rows
        ]

    # ------------------------------------------------------------------ 写操作
    async def create(self, data: TicketCreateIn, user: CurrentUser, ip: str | None) -> TicketOut:
        # 报单阶段不分组（方案 A）：单条报修与批量导入都只写问题本身，专业组留到
        # 一线分派台点「生成建议」后由人确认（adopt 才是唯一写真实组的入口）。
        # 建单时不再跑关键词规则、也不采信导入文件里的「专业组」列——否则等于
        # 把 A 基线建议当成结论写死，一线那一步就没有真正的决策空间了。
        # 也正因如此，建单不再有"无法判定专业组"的失败路径：没判出来也能提单。
        group_code = ticket_rules.UNASSIGNED

        # 权限类判定不看专业组（此刻根本没有组），只按标题/描述的关键词：
        # 漏判权限类是本项目最不可接受的错，宁可早标记，定组时再校验必须落 account。
        is_permission = ticket_rules.is_permission_ticket(data.title, data.description)

        # 报单人/管理员提单都强制绑本人：不让它通过 reporter_id 参数替别人报单、
        # 更替别人验收。批量导入（一线操作）会显式传模板里的 reporter_id，
        # 只有这条路径保留指定归属的能力。
        direct_reporter = user.role_code in (REPORTER_ROLE, ADMIN_ROLE)
        reporter_id = user.id if direct_reporter else (data.reporter_id or user.id)
        ticket = BizTicket(
            ticket_no=await self._new_no(),
            title=data.title,
            description=data.description,
            reporter_id=reporter_id,
            reporter_campus=data.reporter_campus,
            group_code=group_code,
            status="pending",
            is_permission=1 if is_permission else 0,
        )
        for attempt in range(2):
            self.repo.add(ticket)
            try:
                await self.db.flush()
                break
            except IntegrityError:
                # 并发拿到同一个号：撤销这条 insert，换号后重试一次（唯一索引兜底，不靠号段锁）
                await self.db.rollback()
                if attempt == 1:
                    raise BizException(
                        ErrorCode.INTERNAL_ERROR, "工单编号生成冲突，请重试", 500
                    ) from None
                ticket = BizTicket(
                    ticket_no=await self._new_no(),
                    title=data.title,
                    description=data.description,
                    reporter_id=data.reporter_id or user.id,
                    reporter_campus=data.reporter_campus,
                    group_code=group_code,
                    status="pending",
                    is_permission=1 if is_permission else 0,
                )

        self.repo.add_event(
            BizTicketEvent(
                ticket_id=ticket.id,
                action="create",
                operator_id=user.id,
                operator_name=self._raw_name(user),
                summary=f"提单：{data.title}",
                payload={"group_code": group_code, "is_permission": ticket.is_permission},
            )
        )
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="create",
            target=f"ticket:{ticket.ticket_no}",
            detail={"group": group_code},
            ip=ip,
        )
        await self.db.commit()
        # create_at 是服务端默认值，INSERT 后未加载；异步会话惰性加载会抛 MissingGreenlet
        await self.db.refresh(ticket)
        groups = await self._group_map()
        return self._to_out(ticket, groups, {})

    async def check_import(self, rows: list[dict[str, str]]) -> "TicketImportCheckResult":
        """上传前预检：返回库里已存在的（标题+描述）对应工单号，不写任何数据。"""
        from app.schemas.ticket import TicketImportCheckResult, TicketImportDuplicate

        keys = [
            (
                (row.get("title") or "").strip().lower(),
                (row.get("description") or "").strip().lower(),
            )
            for row in rows
        ]
        existing = await self.repo.find_duplicates(keys)
        dups: list[TicketImportDuplicate] = []
        for idx, (row, key) in enumerate(zip(rows, keys, strict=False), start=2):
            if key in existing:
                dups.append(
                    TicketImportDuplicate(
                        row=idx, title=(row.get("title") or "").strip(), ticket_no=existing[key]
                    )
                )
        return TicketImportCheckResult(total=len(rows), duplicates=dups)

    async def import_tickets(
        self, rows: list[dict[str, str]], user: CurrentUser, ip: str | None
    ) -> "TicketImportResult":
        """批量建单：逐行复用 create()，保证与手动建单完全同一套规则。

        每行独立事务（create 自己 commit）——一条坏数据不拖累整批，失败原因逐行回传。
        不设"全有或全无"是刻意的：导入 200 单时让一线按错误清单补几行比重传整批快。
        """
        from app.schemas.ticket import TicketImportError, TicketImportResult

        max_rows = 500
        if len(rows) > max_rows:
            raise BizException(
                ErrorCode.PARAM_INVALID, f"单次最多导入 {max_rows} 条，当前 {len(rows)} 条"
            )

        # 上传去重：库里已有的（标题+描述）不再建单，文件内重复行也只留第一张。
        # 逐行 create 提交在前，这里必须先整体查一次，不能放到循环里查。
        keys = [
            (
                (row.get("title") or "").strip().lower(),
                (row.get("description") or "").strip().lower(),
            )
            for row in rows
        ]
        existing = await self.repo.find_duplicates(keys)
        # 工单归属一律归登录人：报单人/管理员导入都算自己报的、自己验收。
        # 模板已去掉「报单人账号」列，旧模板即使带该列也忽略，不让人以为能指定归属。
        errors: list[TicketImportError] = []
        ticket_nos: list[str] = []
        skipped: list[str] = []
        for idx, row in enumerate(rows, start=2):  # 2 = 跳过表头后的第一行
            title = (row.get("title") or "").strip()
            if not title:
                errors.append(TicketImportError(row=idx, reason="标题为空"))
                continue
            key = keys[idx - 2]
            if key in existing:
                skipped.append(ticket_no := existing[key])
                errors.append(
                    TicketImportError(
                        row=idx,
                        reason=f"重复上传：已有工单 {ticket_no}（标题+描述相同），已跳过，不会新建",
                    )
                )
                continue
            try:
                data = TicketCreateIn(
                    title=title,
                    description=row.get("description") or None,
                    reporter_campus=row.get("reporter_campus") or None,
                )
                out = await self.create(data, user, ip)
                ticket_nos.append(out.ticket_no)
                existing[key] = out.ticket_no  # 同一文件内后续重复行也能拦住
            except BizException as exc:
                errors.append(TicketImportError(row=idx, reason=exc.msg))
            except Exception as exc:  # 单行意外错误也不能中断整批
                errors.append(TicketImportError(row=idx, reason=f"建单失败：{type(exc).__name__}"))

        return TicketImportResult(
            total=len(rows),
            created=len(ticket_nos),
            failed=len(errors),
            errors=errors,
            ticket_nos=ticket_nos,
            skipped_ticket_nos=skipped,
        )

    async def update(
        self, ticket_id: int, data: TicketUpdateIn, user: CurrentUser, ip: str | None
    ) -> TicketOut:
        ticket = await self._require(ticket_id)
        if ticket.status not in {"pending", "assigned"}:
            raise BizException(
                ErrorCode.TICKET_STATUS_ILLEGAL, "工单已开始处理，不能再修改标题与分组"
            )
        changed: dict[str, object] = {}
        if data.title is not None and data.title != ticket.title:
            ticket.title = data.title
            changed["title"] = True
        if data.description is not None:
            ticket.description = data.description
            changed["description"] = True
        if data.reporter_campus is not None:
            ticket.reporter_campus = data.reporter_campus
            changed["campus"] = data.reporter_campus
        if data.group_code is not None and data.group_code != ticket.group_code:
            await self._ensure_group(data.group_code)
            ticket.group_code = data.group_code
            changed["group"] = data.group_code

        # 权限类口径随标题/描述/分组一起重算：三者任一变化都可能改变判定。
        # 只单向"改成账号组就置 1"会留下脏标记——建单时误选过账号组，之后改派到
        # 桌面组仍然带着 1，二线连错分退回都点不了（看着是设备故障，却被当权限类）。
        if data.title is not None or data.description is not None or data.group_code is not None:
            new_flag = ticket_rules.resolve_permission(
                ticket.group_code, ticket.title, ticket.description
            )
            # 未定组单（报单阶段）只按文本更新标记，不强制改组——此刻根本没有组可改，
            # 真正落 account 的校验在 adopt() 定组时做。
            if (
                new_flag == 1
                and ticket.group_code != ticket_rules.UNASSIGNED
                and ticket.group_code != "account"
            ):
                raise BizException(
                    ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                    "该工单涉及账号/权限，请把专业组一并改为「账号权限」后再保存",
                )
            if new_flag != ticket.is_permission:
                ticket.is_permission = new_flag
                changed["permission"] = new_flag
            if new_flag == 1:
                # 权限类工单不能留在候选批次里走批量确认：那条路径此前没有
                # "必须二线"校验，改组后会被一线批量派走（红线绕过）。
                ticket.batch_id = None

        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="update",
            target=f"ticket:{ticket.ticket_no}",
            detail=changed or None,
            ip=ip,
        )
        await self.db.commit()
        groups = await self._group_map()
        names = await self._names([ticket])
        return self._to_out(ticket, groups, names)

    async def recommend(self, ticket_id: int, user: CurrentUser, ip: str | None) -> RecommendOut:
        """产出分派建议。只写一条 recommend 事件，不改工单状态。"""
        ticket = await self._require(ticket_id)
        rec = ticket_rules.recommend(ticket.title, ticket.description)
        history = await self._history(ticket, rec)

        self.repo.add_event(
            BizTicketEvent(
                ticket_id=ticket.id,
                action="recommend",
                operator_id=user.id,
                operator_name=self._raw_name(user),
                summary=rec.reason,
                payload={
                    "group_code": rec.group_code,
                    "confidence": rec.confidence,
                    "is_permission": rec.is_permission,
                    "engine": "rules-v1",
                },
            )
        )
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="recommend",
            target=f"ticket:{ticket.ticket_no}",
            detail={"group": rec.group_code, "confidence": rec.confidence},
            ip=ip,
        )
        await self.db.commit()

        groups = await self._group_map()
        return RecommendOut(
            ticket_id=ticket.id,
            group_code=rec.group_code,
            group_name=groups.get(rec.group_code or "", None),
            confidence=rec.confidence,
            candidates=[
                CandidateOut(
                    group_code=c.group_code,
                    group_name=groups.get(
                        c.group_code, GROUP_LABEL.get(c.group_code, c.group_code)
                    ),
                    score=c.score,
                    hits=c.hits[:6],
                )
                for c in rec.candidates
            ],
            is_permission=rec.is_permission or ticket.is_permission == 1,
            force_second_line=rec.is_permission or ticket.is_permission == 1,
            reason=rec.reason,
            history=history,
        )

    async def history_replies(self, ticket_id: int, viewer: CurrentUser) -> list[TicketBrief]:
        """回复弹窗的同类历史方案参考：只读，不写事件、不改状态。

        和 recommend 的区别是这里不产生分派建议事件——演示时点开回复弹窗不应在
        事件流里堆一堆 recommend 记录，更不能让人误以为工单被重新推荐过。
        以工单**最终专业组**为准（一线可能改过 AI 建议组），关键词仍取规则命中。
        """
        ticket = await self._require(ticket_id)
        self._guard_expert_group(ticket, viewer, "查看历史回复")
        rec = ticket_rules.recommend(ticket.title, ticket.description)
        return await self._history(ticket, rec, group=ticket.group_code)

    async def suggest_reply(self, ticket_id: int, user: CurrentUser) -> ReplySuggestionOut:
        """基于知识库 + 生效 FAQ + 历史方案，生成一份**待人工确认**的回复草稿。

        和知识问答的区别：不建会话、不落问答消息、不写工单事件——回复草稿是给处理人
        参考的，提交与否由人点 reply 决定。任一环节失败只降级为空草稿 + 提示，
        绝不让"AI 帮写"反过来卡住人工手写回复。
        """
        ticket = await self._require(ticket_id)
        self._guard_assignee(ticket, user, "生成建议回复")
        self._guard_expert_group(ticket, user, "生成建议回复")

        question = (
            f"{ticket.title or ''}。{ticket.description or ''}".strip(" 。") or ticket.ticket_no
        )
        trace = AgentTrace(agent_id="reply_suggest", question=question[:500])
        try:
            with trace.span("rag_search", detail="知识库 + FAQ 同池检索"):
                search = await KbService(self.db).search(question, settings.rag_top_k, None)
                faq_hits = await search_faq(question, self.db, settings.rag_top_k)
                hits = merge_faq_hits(search.hits, faq_hits, settings.rag_top_k)
            with trace.span("llm_generate", detail="生成带引用的回复草稿"):
                rag = await pipeline.answer(question, hits)
            trace.finish(
                outputs={
                    "grounded": rag.grounded,
                    "insufficient": rag.insufficient,
                    "hits": len(hits),
                }
            )
            return ReplySuggestionOut(
                draft=rag.answer,
                citations=[c.to_dict() for c in rag.citations],
                grounded=rag.grounded,
                insufficient=rag.insufficient,
                note=rag.note,
                trace_url=trace_url(trace.run_id),
            )
        except Exception as exc:  # noqa: BLE001 - 生成是增强项，异常必须降级
            logger.warning("回复建议生成降级：ticket=%s err=%s", ticket.ticket_no, exc)
            trace.finish(error=str(exc))
            return ReplySuggestionOut(
                draft="",
                note=f"生成建议失败，请手写回复（{exc}）"[:300],
                trace_url=trace_url(trace.run_id),
            )

    async def adopt(
        self, ticket_id: int, data: AdoptIn, user: CurrentUser, ip: str | None
    ) -> TicketOut:
        ticket = await self._require(ticket_id)
        if ticket.status not in {"pending", "assigned"}:
            raise BizException(
                ErrorCode.TICKET_STATUS_ILLEGAL,
                f"工单当前为「{STATUS_LABEL.get(ticket.status, ticket.status)}」，不能再分派",
            )

        # 定组入口：报单时 group_code=unassigned，一线采纳时必须选定真实专业组，
        # 这是工单从"未定组"变为"已定组"的唯一路径。存量单已有真实组时，
        # data.group_code 可空（保持原组改派处理人）。
        target_group = data.group_code or ticket.group_code
        if not target_group or target_group == ticket_rules.UNASSIGNED:
            raise BizException(ErrorCode.PARAM_INVALID, "请先选定专业组，再分派给二线")
        await self._ensure_group(target_group)

        assignee = await self.users.get_by_id(data.assignee_id)
        if assignee is None or assignee.status != 1:
            raise BizException(ErrorCode.PARAM_INVALID, "处理人不存在或已停用")
        assignee_role = await self.roles.get_by_id(assignee.role_id)

        # 权限类红线：必须二线处理，且只能待在「账号权限」组。
        # 分组先定再判定——否则把权限单改派到桌面组、派给桌面二线也能过；落地后
        # 二线既不能退回一线（红线）、又不该处理账号问题，这张单就彻底卡死了。
        # 反过来，普通单改到账号组也要按权限类走：原来只看历史标记，漏了这一侧。
        # 建单时 is_permission 已按文本关键词判过，这里叠加"是否账号组"再算一次口径。
        effective_permission = ticket_rules.resolve_permission(
            target_group, ticket.title, ticket.description
        )
        if effective_permission == 1:
            if target_group != "account":
                raise BizException(
                    ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                    "权限类工单只能分派给「账号权限」组，不能改派到其他专业组",
                )
            if assignee_role is None or assignee_role.code != SECOND_LINE_ROLE:
                raise BizException(
                    ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                    "权限类工单必须指派给二线工程师",
                )
            if user.role_code == FRONTLINE_ROLE:
                raise BizException(
                    ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                    "权限类工单一线不可采纳推荐结果，请转二线处理",
                )

        if target_group != ticket.group_code:
            ticket.group_code = target_group
        # 定组/改组都重算权限类标记：账号组直接为权限类，其余组按标题/描述判。
        # 建单时只按文本判过一次，现在有了组，必须把"账号组一律权限类"这条叠上。
        if effective_permission != ticket.is_permission:
            ticket.is_permission = effective_permission

        # 二线各管一类：指派给二线时，其负责类别必须匹配工单最终专业组。
        # 前端下拉已按组过滤，这里再兜底一次接口直调（否则能把桌面单派给网络专家）。
        if (
            assignee_role is not None
            and assignee_role.code == SECOND_LINE_ROLE
            and assignee.expert_group
            and assignee.expert_group != ticket.group_code
        ):
            raise BizException(
                ErrorCode.PARAM_INVALID,
                f"该工程师负责的类别与工单专业组（{ticket.group_code}）不符，不能指派",
            )

        from_status = ticket.status
        ticket.assignee_id = assignee.id
        ticket.status = "assigned"

        action = "reassign" if (data.action == "reassign" or from_status == "assigned") else "adopt"
        # 操作人 ≠ 处理人：操作人是当前登录的派单人（operator_name 快照），
        # 处理人是被指派的工程师。summary 与 payload 都显式带上两者，前端时间线据此展示。
        operator_label = mask_name(user.name) or user.username
        assignee_label = mask_name(assignee.name) or assignee.username
        base_summary = f"{operator_label} 指派给 {assignee_label}"
        self.repo.add_event(
            BizTicketEvent(
                ticket_id=ticket.id,
                action=action,
                operator_id=user.id,
                operator_name=self._raw_name(user),
                summary=f"{base_summary}；{data.note}" if data.note else base_summary,
                payload={
                    "from": from_status,
                    "to": "assigned",
                    "group_code": ticket.group_code,
                    "operator_id": user.id,
                    "operator_name": operator_label,
                    "assignee_id": assignee.id,
                    "assignee_name": assignee_label,
                    "is_permission": ticket.is_permission,
                },
            )
        )
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action=action,
            target=f"ticket:{ticket.ticket_no}",
            detail={"group": ticket.group_code, "assignee_id": assignee.id},
            ip=ip,
        )
        await self.db.commit()
        groups = await self._group_map()
        names = {**await self._names([ticket]), assignee.id: assignee.name}
        return self._to_out(ticket, groups, names)

    async def redirect(
        self, ticket_id: int, data: RedirectIn, user: CurrentUser, ip: str | None
    ) -> TicketOut:
        """二线错分处理：普通单退回待分派池，权限类单转派给账号权限组二线。

        约束（红线与进度保护）：
        - 只允许 assigned 状态：已开始处理的单不退回，避免丢失进度与回复；
        - 权限类不能退回一线（账号问题必须二线处理），改为按 transferee_id 直接转派
          给账号权限组二线，状态保持 assigned、不打 is_redirected 红标；
        - 只能退指派给自己的单（_guard_assignee），主管/管理员全局放行。

        普通单退回后状态回到 pending、清空处理人、打 is_redirected=1：
        一线在待分派队列能看到红标并重新分派，实现红线"一键改回"。
        """
        ticket = await self._require(ticket_id)
        self._guard(ticket, {"assigned"}, "错分退回")
        self._guard_assignee(ticket, user, "错分退回")
        self._guard_expert_group(ticket, user, "错分退回")
        if ticket.is_permission == 1:
            return await self._transfer_permission(ticket, data, user, ip)

        if data.suggest_group_code:
            await self._ensure_group(data.suggest_group_code)

        # 建议回退到谁/哪个组：把 id/code 连同可读姓名一起存进事件 payload，
        # 否则一线在详情里只看到一串 id，不知道当初建议派给谁。
        suggest_assignee_name = None
        if data.suggest_assignee_id:
            suggested = await self.users.get_by_id(data.suggest_assignee_id)
            if suggested is not None:
                suggest_assignee_name = self._raw_name(suggested)
        suggest_group_name = None
        if data.suggest_group_code:
            groups_for_payload = await self._group_map()
            suggest_group_name = (
                groups_for_payload.get(data.suggest_group_code)
                or GROUP_LABEL.get(data.suggest_group_code)
                or data.suggest_group_code
            )

        from_status = ticket.status
        ticket.status = "pending"
        ticket.assignee_id = None
        ticket.is_redirected = 1
        self.repo.add_event(
            BizTicketEvent(
                ticket_id=ticket.id,
                action="redirect",
                operator_id=user.id,
                operator_name=self._raw_name(user),
                summary=f"错分退回：{data.reason}",
                payload={
                    "from": from_status,
                    "to": "pending",
                    "reason": data.reason,
                    "suggest_group_code": data.suggest_group_code,
                    "suggest_group_name": suggest_group_name,
                    "suggest_assignee_id": data.suggest_assignee_id,
                    "suggest_assignee_name": suggest_assignee_name,
                },
            )
        )
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="redirect",
            target=f"ticket:{ticket.ticket_no}",
            detail={"reason": data.reason, "group": data.suggest_group_code},
            ip=ip,
        )
        await self.db.commit()
        groups = await self._group_map()
        names = await self._names([ticket])
        return self._to_out(ticket, groups, names)

    async def _transfer_permission(
        self, ticket: BizTicket, data: RedirectIn, user: CurrentUser, ip: str | None
    ) -> TicketOut:
        """权限类单的"错分处理"：不退回一线，直接换成账号权限组二线。

        红线要防的是"账号问题被一线处理"，不是"这张单不许改派"。所以这里保持
        assigned、把处理人换正确，一线队列里不出现红标——它压根没回到一线。
        """
        if not data.transferee_id:
            raise BizException(
                ErrorCode.PARAM_INVALID,
                "权限类工单不能退回一线，请选择「账号权限」组的接收人转派",
            )
        target = await self.users.get_by_id(data.transferee_id)
        if target is None or target.status != 1:
            raise BizException(ErrorCode.PARAM_INVALID, "接收人不存在或已停用")
        if target.id == user.id:
            raise BizException(ErrorCode.PARAM_INVALID, "接收人不能是自己")
        target_role = await self.roles.get_by_id(target.role_id)
        if target_role is None or target_role.code != SECOND_LINE_ROLE:
            raise BizException(
                ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                "权限类工单只能转派给二线工程师",
            )
        if target.expert_group != "account":
            raise BizException(
                ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                "权限类工单只能转派给「账号权限」组二线",
            )

        from_group = ticket.group_code
        from_assignee_id = ticket.assignee_id
        # 权限类必须落在账号组：存量里被误派的单借这次转派一并归位
        ticket.group_code = "account"
        ticket.is_permission = 1
        ticket.assignee_id = target.id
        ticket.status = "assigned"
        target_label = target.name or target.username
        self.repo.add_event(
            BizTicketEvent(
                ticket_id=ticket.id,
                action="redirect",
                operator_id=user.id,
                operator_name=self._raw_name(user),
                summary=f"错分转派：{data.reason}（转给 {target_label}）",
                payload={
                    "from": "assigned",
                    "to": "assigned",
                    "mode": "transfer",
                    "reason": data.reason,
                    "from_group": from_group,
                    "to_group": "account",
                    "from_assignee_id": from_assignee_id,
                    "to_assignee_id": target.id,
                    "to_assignee_name": target_label,
                },
            )
        )
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="redirect",
            target=f"ticket:{ticket.ticket_no}",
            detail={"reason": data.reason, "transfer_to": target.id},
            ip=ip,
        )
        await self.db.commit()
        groups = await self._group_map()
        names = await self._names([ticket])
        return self._to_out(ticket, groups, names)

    async def start(self, ticket_id: int, user: CurrentUser, ip: str | None) -> TicketOut:
        ticket = await self._require(ticket_id)
        self._guard(ticket, {"assigned"}, "开始处理")
        self._guard_assignee(ticket, user, "开始处理")
        self._guard_expert_group(ticket, user, "开始处理")
        self._transition(ticket, "processing", "start", user, "开始处理")
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="start",
            target=f"ticket:{ticket.ticket_no}",
            ip=ip,
        )
        await self.db.commit()
        return self._to_out(ticket, await self._group_map(), await self._names([ticket]))

    async def reply(
        self, ticket_id: int, data: ReplyIn, user: CurrentUser, ip: str | None
    ) -> TicketOut:
        ticket = await self._require(ticket_id)
        self._guard(ticket, {"assigned", "processing"}, "回复")
        self._guard_assignee(ticket, user, "回复")
        self._guard_expert_group(ticket, user, "回复")
        # 回复内容进事件而不进工单表：回复可以多次修订，工单表只保留最终状态
        # 二线写完方案直接进入待报单人确认，不再经过"提交复核/待复核"这道自检
        self._transition(ticket, "pending_confirm", "reply", user, data.content)
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="reply",
            target=f"ticket:{ticket.ticket_no}",
            ip=ip,
        )
        await self.db.commit()
        return self._to_out(ticket, await self._group_map(), await self._names([ticket]))

    async def confirm(
        self, ticket_id: int, data: EffectivenessIn, user: CurrentUser, ip: str | None
    ) -> TicketOut:
        """报修验收：有效关单，无效带反馈退回原二线本人重做。

        验收权限：报单人只能验自己提的单；管理员可验任意单（功能最全），
        但无论谁验，事件里都同时记下「报单人」和「验收人」两个身份，
        管理员代验时明确标注，便于事后追溯是谁替谁做的判定。
        无效时保留原处理人、状态回 assigned、不改派不换人，红标靠事件里
        effective=False 与反馈原因体现，让二线一眼看到"用户说没解决，按反馈重做"。

        FAQ 沉淀不归验收人：报单人是厂里员工，只负责验收，不懂什么值得沉淀。
        故 faq_candidate 在服务端强制置 False，前端也不再暴露该勾选项；
        沉淀候选由服务方（二线/主管）在别处发起，避免抓接口绕过权限。
        """
        ticket = await self._require(ticket_id)
        self._guard(ticket, {"pending_confirm"}, "验收确认")
        # 验收权：管理员可验任意单；其他角色（报单人）只能验自己的单。
        is_admin = user.role_code == ADMIN_ROLE
        if not is_admin and ticket.reporter_id != user.id:
            raise BizException(ErrorCode.FORBIDDEN, "只能验收自己提交的工单", 403)
        if not data.effective and not (data.reason or "").strip():
            raise BizException(ErrorCode.PARAM_INVALID, "反馈无效时必须填写原因")

        # 审计三要素：报单人是谁、验收人是谁、是否管理员代验。
        # 姓名取真实值存进事件快照（出参才脱敏），保证事后追溯不因改名而失真。
        names = await self._names([ticket])
        reporter_name = names.get(ticket.reporter_id) if ticket.reporter_id else None
        verifier_name = self._raw_name(user)
        same_person = ticket.reporter_id == user.id
        audit = {
            "reporter_id": ticket.reporter_id,
            "reporter_name": reporter_name,
            "verifier_id": user.id,
            "verifier_name": verifier_name,
            "verified_by_admin": is_admin and not same_person,
        }
        # FAQ 沉淀权不归验收人：无论前端/接口传什么，这里一律不接受，
        # 防止抓接口绕过。沉淀候选由服务方在别的入口发起。
        faq_candidate = False

        if data.effective:
            who = "报单人本人" if same_person else f"管理员 {verifier_name} 代验"
            self._transition(
                ticket,
                "closed",
                "confirm",
                user,
                data.note or f"{who}确认：问题已解决",
                payload={
                    "effective": True,
                    "reason": None,
                    "faq_candidate": faq_candidate,
                    **audit,
                },
            )
        else:
            who = "报单人" if same_person else f"管理员 {verifier_name} 代验"
            # 打上"退回重做"标记并保留原处理人，让二线在列表一眼识别
            # 这是用户验收打回的单，而不是新分派的单。
            ticket.is_returned = 1
            self._transition(
                ticket,
                "assigned",
                "confirm",
                user,
                data.note or f"{who}反馈未解决，退回本人重做：{data.reason}",
                payload={
                    "effective": False,
                    "reason": data.reason,
                    "faq_candidate": False,
                    "return_to": "assigned",
                    **audit,
                },
            )
        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="confirm",
            target=f"ticket:{ticket.ticket_no}",
            detail={"effective": data.effective, "reason": data.reason, **audit},
            ip=ip,
        )

        await self.db.commit()

        # 有效闭环 → FAQ 候选自动进池（同步落原始版 + 后台 Agent 精修）。
        # 这是附加链路：on_ticket_closed 内部已吞掉所有异常，绝不因 FAQ 沉淀失败
        # 而让报单人的验收请求失败；关单结果在上方已 commit 落定。
        if data.effective:
            from app.services import faq_auto

            await faq_auto.on_ticket_closed(self.db, ticket, effective=True)

        return self._to_out(ticket, await self._group_map(), await self._names([ticket]))

    # ------------------------------------------------------------------ 同源批次
    async def scan_batches(self, user: CurrentUser, ip: str | None) -> list[BatchOut]:
        """扫描待分派工单，产出 candidate 批次（不自动合并）。

        权限类单一律不参与合并：每张权限单的对象、时限都不同，合并会掩盖个体差异，
        且红线要求权限类逐单二线处理。
        """
        pending = await self.repo.pending_without_batch()
        buckets: dict[str, list[BizTicket]] = {}
        for t in pending:
            if t.is_permission == 1:
                continue
            # 未定组单不参与归并：它们此刻全是 unassigned，指纹只剩园区+标题，
            # 会把不同专业的单凑成一批；而且归并批次自带 group_code，定组前合并
            # 等于替一线做了决定。等 adopt() 定组后再进入下一轮扫描。
            if t.group_code == ticket_rules.UNASSIGNED:
                continue
            sig = ticket_rules.source_signature(t.group_code, t.reporter_campus, t.title)
            buckets.setdefault(sig, []).append(t)

        created: list[BatchOut] = []
        groups = await self._group_map()
        for sig, tickets in buckets.items():
            if len(tickets) < 2:
                continue
            window_start = min(t.create_at for t in tickets)
            window_end = max(t.create_at for t in tickets)
            existing = await self.repo.find_batch_by_sig(sig)
            if existing:
                # 已有候选批次：把新单并进去，而不是再造一个同指纹批次
                existing.ticket_count += len(tickets)
                existing.window_end = max(existing.window_end, window_end)
                for t in tickets:
                    t.batch_id = existing.id
                created.append(self._batch_out(existing, groups))
                continue

            batch = BizTicketBatch(
                batch_no=await self.repo.next_batch_no(f"BT-{datetime.now():%Y%m%d}-"),
                source_sig=sig,
                group_code=tickets[0].group_code,
                campus=tickets[0].reporter_campus,
                window_start=window_start,
                window_end=window_end,
                ticket_count=len(tickets),
                status="candidate",
            )
            self.repo.add_batch(batch)
            await self.db.flush()
            for t in tickets:
                t.batch_id = batch.id
            created.append(self._batch_out(batch, groups))

        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action="scan-batches",
            target=None,
            detail={"created": len(created)},
            ip=ip,
        )
        await self.db.commit()
        return created

    async def list_batches(self, status: str | None) -> list[BatchOut]:
        groups = await self._group_map()
        return [self._batch_out(b, groups) for b in await self.repo.list_batches(status=status)]

    async def confirm_batch(
        self, data: BatchConfirmIn, user: CurrentUser, ip: str | None
    ) -> BatchOut:
        batch = await self.repo.get_batch(data.batch_id)
        if batch is None:
            raise BizException(ErrorCode.PARAM_INVALID, "批次不存在", 404)
        if batch.status != "candidate":
            raise BizException(ErrorCode.TICKET_STATUS_ILLEGAL, "该批次已处理，不能重复确认")

        tickets = await self.repo.tickets_of_batch(batch.id)
        if data.action == "dismiss":
            batch.status = "dismissed"
            batch.note = data.note
            # 解除关联：被忽略的批次不应继续影响后续扫描
            for t in tickets:
                t.batch_id = None
        else:
            assignee = None
            if data.assignee_id:
                assignee = await self.users.get_by_id(data.assignee_id)
                if assignee is None or assignee.status != 1:
                    raise BizException(ErrorCode.PARAM_INVALID, "处理人不存在或已停用")
            batch.status = "confirmed"
            batch.confirmed_by = user.id
            batch.confirmed_at = datetime.now()
            batch.note = data.note
            # 红线补齐：adopt() 已限制权限类工单必须二线，批量确认此前没有这层校验。
            # 先全量校验再改状态，避免校验到第 2 单时第 1 单已被改掉。
            for t in tickets:
                if t.status != "pending" or t.is_permission != 1:
                    continue
                if user.role_code == FRONTLINE_ROLE:
                    raise BizException(
                        ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                        "权限类工单一线不可批量确认，请转二线处理",
                    )
                if assignee is None:
                    raise BizException(
                        ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                        "权限类工单必须明确指派给二线工程师",
                    )
                role = await self.roles.get_by_id(assignee.role_id)
                if role is None or role.code != SECOND_LINE_ROLE:
                    raise BizException(
                        ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE,
                        "权限类工单必须指派给二线工程师",
                    )
            for t in tickets:
                if t.status == "pending" and assignee is not None:
                    # 只合并、未选处理人时保持 pending，继续留在待分派队列。
                    # 旧实现无论有无 assignee 都改 assigned，导致无处理人的"已分派"死单：
                    # 二线接不了（_guard_assignee 无 assignee_id 拒绝），一线也看不到了。
                    t.status = "assigned"
                    t.assignee_id = assignee.id
                self.repo.add_event(
                    BizTicketEvent(
                        ticket_id=t.id,
                        action="batch_merge",
                        operator_id=user.id,
                        operator_name=self._raw_name(user),
                        summary=f"并入批次 {batch.batch_no}（{batch.ticket_count} 单）",
                        payload={"batch_id": batch.id, "batch_no": batch.batch_no},
                    )
                )

        await op_log_service.record(
            self.db,
            user,
            module="ticket",
            action=f"batch-{data.action}",
            target=f"batch:{batch.batch_no}",
            detail={"tickets": batch.ticket_count, "assignee_id": data.assignee_id},
            ip=ip,
        )
        await self.db.commit()
        return self._batch_out(batch, await self._group_map())

    # ------------------------------------------------------------------ 内部工具
    async def _require(self, ticket_id: int) -> BizTicket:
        ticket = await self.repo.get_by_id(ticket_id)
        if ticket is None:
            raise BizException(ErrorCode.TICKET_NOT_FOUND, "工单不存在", 404)
        return ticket

    async def _ensure_group(self, group_code: str) -> None:
        codes = {d.dict_key for d in await self.dicts.list_by_type("ticket_group")}
        if group_code not in codes:
            raise BizException(ErrorCode.PARAM_INVALID, f"专业组不存在：{group_code}")

    async def _new_no(self) -> str:
        return await self.repo.next_no(f"TS-{datetime.now():%Y%m%d}-")

    def _raw_name(self, user: CurrentUser) -> str:
        # 事件表存姓名快照（出参再脱敏）：账号改名/停用后，历史事件仍能说清是谁操作的
        return user.name or user.username

    def _guard(self, ticket: BizTicket, allowed: set[str], action: str) -> None:
        if ticket.status not in allowed:
            raise BizException(
                ErrorCode.TICKET_STATUS_ILLEGAL,
                f"当前状态「{STATUS_LABEL.get(ticket.status, ticket.status)}」不支持{action}",
            )

    def _guard_assignee(self, ticket: BizTicket, user: CurrentUser, action: str) -> None:
        """二线只能处理指派给自己的工单；主管/管理员保留全局处理能力。

        权限层放行 ticket:review 是为了让二线能回复/提交复核，但 review 本身
        是团队共享的复核权，不能顺带获得改别人处理中工单的能力。
        """
        if user.role_code == SECOND_LINE_ROLE and ticket.assignee_id != user.id:
            raise BizException(
                ErrorCode.FORBIDDEN,
                f"该工单指派给其他工程师，不能{action}",
                403,
            )

    def _guard_expert_group(self, ticket: BizTicket, user: CurrentUser, action: str) -> None:
        """二线只能处理自己负责类别（expert_group）的工单。

        五个二线各管一类。列表已按组过滤（前端看不到别组），这里再拦一层接口直调：
        即便有人拿到别组工单 id，直接 POST 处理接口也会被拒。用 getattr 是因为
        部分单测用 SimpleNamespace 只构造 assignee_id，没有 group_code。
        未绑定组别的二线（历史账号）不拦，避免老账号被完全锁死。
        """
        if user.role_code != SECOND_LINE_ROLE or not user.expert_group:
            return
        ticket_group = getattr(ticket, "group_code", None)
        # ticket_group 为空说明桩对象没带组别（旧测试用），无信息可判则放行；
        # 线上 BizTicket 一定有 group_code，正常工单的跨组会被拦住。
        if ticket_group is not None and ticket_group != user.expert_group:
            raise BizException(
                ErrorCode.FORBIDDEN,
                f"该工单属于其他专业组，不在你负责的类别，不能{action}",
                403,
            )

    def _transition(
        self,
        ticket: BizTicket,
        to_status: str,
        action: str,
        user: CurrentUser,
        summary: str,
        payload: dict | None = None,
    ) -> None:
        """状态流转的唯一出口：写状态 + 追加事件，两者必须同时发生。"""
        from_status = ticket.status
        ticket.status = to_status
        if to_status == "closed":
            ticket.closed_at = datetime.now()
        self.repo.add_event(
            BizTicketEvent(
                ticket_id=ticket.id,
                action=action,
                operator_id=user.id,
                operator_name=self._raw_name(user),
                summary=summary,
                payload={"from": from_status, "to": to_status, **(payload or {})},
            )
        )

    async def _history(
        self, ticket: BizTicket, rec: Recommendation, group: str | None = None
    ) -> list[TicketBrief]:
        # group 可显式指定：回复弹窗按工单最终专业组取历史，不受 AI 建议组漂移影响。
        group = group or rec.group_code or ticket.group_code
        keywords = rec.candidates[0].hits if rec.candidates else []
        rows = await self.repo.closed_history(
            group_code=group, keywords=keywords, exclude_id=ticket.id
        )
        summaries = await self.repo.reply_summaries([r.id for r in rows])
        return [
            TicketBrief(
                id=r.id,
                ticket_no=r.ticket_no,
                title=r.title,
                group_code=r.group_code,
                closed_at=r.closed_at,
                reply_excerpt=(summaries.get(r.id) or "")[:120] or None,
            )
            for r in rows
        ]

    def _batch_out(self, b: BizTicketBatch, groups: dict[str, str]) -> BatchOut:
        return BatchOut(
            id=b.id,
            batch_no=b.batch_no,
            source_sig=b.source_sig,
            group_code=b.group_code,
            group_name=groups.get(b.group_code, GROUP_LABEL.get(b.group_code, b.group_code)),
            campus=b.campus,
            window_start=b.window_start,
            window_end=b.window_end,
            ticket_count=b.ticket_count,
            status=b.status,
            confirmed_by=b.confirmed_by,
            confirmed_at=b.confirmed_at,
            note=b.note,
        )
