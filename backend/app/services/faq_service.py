"""FAQ 业务：候选起草 → 人工复核生效 → 版本快照与对比。

红线落点（requirements / agent_spec）：
- 未复核不得生效 → confirm() 只接受 pending 候选，非 pending 一律 3004；
- 版本号只增不减 → 版本表没有 UPDATE/DELETE 接口，version_no 恒为「现行最大 + 1」，
  uq_faq_doc_version 唯一键兜底并发；内容是冻结快照，不随候选改动；
- 不得自动发布 FAQ → 生效只能由带 faq:confirm 权限的人调用 confirm()，本模块无任何自动触发；
- 起草人不得复核自己的候选 → confirm()/reject() 校验 proposer_id != user.id（3003），
  与工单域"一线提的候选二线批"同构，防止自审自批。
"""

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.faq import BizFaqCandidate, BizFaqVersion
from app.repositories.faq_repo import FaqRepository
from app.repositories.user_repo import UserRepository
from app.schemas.faq import (
    CANDIDATE_STATUS_LABEL,
    FaqCandidateCreateIn,
    FaqCandidateOut,
    FaqConfirmIn,
    FaqEntryCreateIn,
    FaqEntryOut,
    FaqEntryUpdateIn,
    FaqRejectIn,
    FaqVersionDiffOut,
    FaqVersionOut,
)
from app.services import op_log_service
from app.utils.desensitize import mask_name
from app.utils.diff import unified_diff_lines


def _titles_related(a: str, b: str) -> bool:
    """两条 FAQ 标题是否像同一主题：字符集合重合 ≥ 35%。

    不引第三方分词库（演示环境无外网依赖），用汉字/连续英文词元 approximation。
    阈值刻意宽松：同一问题的不同表述仍能归入；完全无关的主题（共享盘 vs Outlook）拦下。
    """
    import re  # noqa: PLC0415

    def tokens(text: str) -> set[str]:
        parts = re.findall(r"[a-zA-Z]{2,}|\d+|[\u4e00-\u9fff]", text.lower())
        # 单字噪声太大：至少两字才作为有效词元，但中文按相邻双字切
        han = "".join(p for p in parts if len(p) == 1)
        return set(parts) | {han[i : i + 2] for i in range(len(han) - 1)}

    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.35


class FaqService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = FaqRepository(db)
        self.users = UserRepository(db)

    # ------------------------------------------------------------------ 出参转换
    async def _name_map(self, ids: list[int | None]) -> dict[int, str]:
        return await self.users.names_by_ids([i for i in ids if i])

    async def _candidate_out(self, c: BizFaqCandidate) -> FaqCandidateOut:
        names = await self._name_map([c.proposer_id, c.reviewer_id])
        return FaqCandidateOut(
            id=c.id,
            title=c.title,
            content=c.content,
            source_event_ids=c.source_event_ids,
            status=c.status,
            proposer_id=c.proposer_id,
            proposer_name=mask_name(names.get(c.proposer_id)) if c.proposer_id else None,
            reviewer_id=c.reviewer_id,
            reviewer_name=mask_name(names.get(c.reviewer_id)) if c.reviewer_id else None,
            reviewed_at=c.reviewed_at,
            review_remark=c.review_remark,
            create_at=c.create_at,
        )

    async def _version_out(self, v: BizFaqVersion) -> FaqVersionOut:
        names = await self._name_map([v.created_by])
        return FaqVersionOut(
            id=v.id,
            doc_key=v.doc_key,
            version_no=v.version_no,
            candidate_id=v.candidate_id,
            title=v.title,
            content=v.content,
            effective_at=v.effective_at,
            created_by=v.created_by,
            created_by_name=mask_name(names.get(v.created_by)) if v.created_by else None,
            create_at=v.create_at,
        )

    # ------------------------------------------------------------------ 查询
    async def list_candidates(
        self,
        *,
        offset: int,
        limit: int,
        status: str | None,
        keyword: str | None,
        proposer_id: int | None = None,
    ) -> tuple[list[FaqCandidateOut], int]:
        rows, total = await self.repo.list_candidates(
            offset=offset, limit=limit, status=status, keyword=keyword, proposer_id=proposer_id
        )
        return [await self._candidate_out(c) for c in rows], total

    async def get_candidate(self, candidate_id: int) -> FaqCandidateOut:
        return await self._candidate_out(await self._require_candidate(candidate_id))

    async def list_entries(
        self, *, offset: int, limit: int, keyword: str | None
    ) -> tuple[list[FaqEntryOut], int]:
        rows, total = await self.repo.list_entries(offset=offset, limit=limit, keyword=keyword)
        return [
            FaqEntryOut(
                doc_key=v.doc_key,
                latest_version=v.version_no,
                title=v.title,
                content=v.content,
                # candidate_id 为空 = 管理员手工录入；否则由工单候选复核而来
                source="manual" if v.candidate_id is None else "ticket",
                effective_at=v.effective_at,
                create_at=v.create_at,
            )
            for v in rows
        ], total

    async def list_versions(self, doc_key: str) -> list[FaqVersionOut]:
        rows = await self.repo.list_versions(doc_key)
        if not rows:
            raise BizException(ErrorCode.FAQ_NOT_FOUND, "FAQ 条目不存在", 404)
        return [await self._version_out(v) for v in rows]

    async def compare(self, doc_key: str, base_no: int, target_no: int) -> FaqVersionDiffOut:
        base = await self._require_version(doc_key, base_no)
        target = await self._require_version(doc_key, target_no)
        diff = unified_diff_lines(
            base.content,
            target.content,
            base_label=f"v{base_no}（{base.title}）",
            target_label=f"v{target_no}（{target.title}）",
        )
        return FaqVersionDiffOut(
            doc_key=doc_key, base_version=base_no, target_version=target_no, diff=diff
        )

    # ------------------------------------------------------------------ 管理员手工维护
    async def create_entry(
        self, data: FaqEntryCreateIn, user: CurrentUser, ip: str | None
    ) -> FaqEntryOut:
        """管理员手工新建 FAQ：直接生效 v1，不走候选复核（人工写的不需他人背书）。"""
        title = data.title.strip()
        duplicate = await self.repo.find_by_title(title)
        if duplicate:
            raise BizException(
                ErrorCode.PARAM_INVALID,
                f"已存在同名 FAQ「{duplicate.title}」（{duplicate.doc_key}），请直接编辑该条目",
            )
        doc_key = f"FAQ-{uuid.uuid4().hex[:12]}"
        version = BizFaqVersion(
            doc_key=doc_key,
            version_no=1,
            candidate_id=None,  # 空 = 手工录入，区别于工单沉淀
            title=title,
            content=data.content,
            effective_at=datetime.now(),
            created_by=user.id,
        )
        self.repo.add_version(version)
        await self._record(user, "create", f"faq:{doc_key}#v1", {"title": title[:100]}, ip)
        await self.db.commit()
        await self.db.refresh(version)
        return self._entry_out(version)

    async def update_entry(
        self, doc_key: str, data: FaqEntryUpdateIn, user: CurrentUser, ip: str | None
    ) -> FaqEntryOut:
        """管理员编辑 FAQ：生成新版本，旧版本冻结保留（版本机制不因人工入口而失效）。"""
        current = await self.repo.get_latest(doc_key)
        if current is None:
            raise BizException(ErrorCode.FAQ_NOT_FOUND, "FAQ 条目不存在", 404)
        title = data.title.strip()
        if title != current.title:
            dup = await self.repo.find_by_title(title)
            if dup and dup.doc_key != doc_key:
                raise BizException(
                    ErrorCode.PARAM_INVALID,
                    f"已存在同名 FAQ「{dup.title}」（{dup.doc_key}），不能改成重名标题",
                )
        version = BizFaqVersion(
            doc_key=doc_key,
            version_no=current.version_no + 1,
            candidate_id=None,
            title=title,
            content=data.content,
            effective_at=datetime.now(),
            created_by=user.id,
        )
        self.repo.add_version(version)
        await self._record(
            user,
            "update",
            f"faq:{doc_key}#v{version.version_no}",
            {"title": title[:100], "base_version": current.version_no},
            ip,
        )
        await self.db.commit()
        await self.db.refresh(version)
        return self._entry_out(version)

    async def offline_entry(self, doc_key: str, user: CurrentUser, ip: str | None) -> int:
        """下架：全部版本软删，问答不再召回，但历史版本仍可按 doc_key 审计。"""
        current = await self.repo.get_latest(doc_key)
        if current is None:
            raise BizException(ErrorCode.FAQ_NOT_FOUND, "FAQ 条目不存在", 404)
        count = await self.repo.offline(doc_key)
        await self._record(user, "offline", f"faq:{doc_key}", {"versions": count}, ip)
        await self.db.commit()
        return count

    async def _record(
        self,
        user: CurrentUser,
        action: str,
        target: str,
        detail: dict,
        ip: str | None,
    ) -> None:
        await op_log_service.record(
            self.db, user, module="faq", action=action, target=target, detail=detail, ip=ip
        )

    @staticmethod
    def _entry_out(v: BizFaqVersion) -> FaqEntryOut:
        return FaqEntryOut(
            doc_key=v.doc_key,
            latest_version=v.version_no,
            title=v.title,
            content=v.content,
            source="manual" if v.candidate_id is None else "ticket",
            effective_at=v.effective_at,
            create_at=v.create_at,
        )

    # ------------------------------------------------------------------ 起草
    async def propose(
        self, data: FaqCandidateCreateIn, user: CurrentUser, ip: str | None
    ) -> FaqCandidateOut:
        candidate = BizFaqCandidate(
            title=data.title,
            content=data.content,
            source_event_ids=data.source_event_ids,
            status="pending",
            proposer_id=user.id,
        )
        self.repo.add(candidate)
        await op_log_service.record(
            self.db,
            user,
            module="faq",
            action="propose",
            target=f"faq-candidate:{data.title[:50]}",
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(candidate)
        return await self._candidate_out(candidate)

    # ------------------------------------------------------------------ 闭环自动沉淀
    async def auto_from_closed_ticket(
        self, ticket_no: str, title: str, content: str, source_event_ids: list[int]
    ) -> int | None:
        """工单验收有效关单后，同步落一条"原始记录版"候选，保证闭环即进池。

        纯 DB 写、零 LLM 调用——关单主流程不能被模型拖慢或拖垮。标题精确匹配判重：
        一张工单（标题）无论验收多少次，只会自动生成一条候选；主管/manual 已存在的
        同名候选也跳过。真正的内容整理交给后台 FAQ Agent 的 refine_auto_draft() 完成。

        返回新候选 id（供后台精修定位）；已存在或失败返回 None。
        """
        title = title.strip()
        if not title:
            return None
        existing, _ = await self.repo.list_candidates(offset=0, limit=1, status=None, keyword=title)
        # keyword 是模糊匹配，必须再精确比对一次，避免"打印机卡纸"命中"3 楼打印机卡纸"
        if any(c.title == title for c in existing):
            return None

        candidate = BizFaqCandidate(
            title=title,
            content=content,
            source_event_ids=source_event_ids,
            status="pending",
            proposer_id=None,  # Agent/系统起草；自审红线（proposer != reviewer）天然不触发
        )
        self.repo.add(candidate)
        await self.db.commit()
        await self.db.refresh(candidate)
        return candidate.id

    async def refine_auto_draft(self, candidate_id: int, title: str, content: str) -> bool:
        """后台 FAQ Agent 精修：把"原始记录版"更新为四段草稿。

        只在候选仍为 pending、且来源为系统（proposer_id=None）时更新——
        主管已复核的候选绝不被后台任务回改。失败由调用方吞掉，不影响关单。
        """
        candidate = await self.repo.get_candidate(candidate_id)
        if candidate is None or candidate.is_deleted == 1 or candidate.status != "pending":
            return False
        if candidate.proposer_id is not None:
            return False
        candidate.title = title.strip()[:200] or candidate.title
        candidate.content = content
        await self.db.commit()
        return True

    # ------------------------------------------------------------------ 复核生效
    async def confirm(
        self, candidate_id: int, data: FaqConfirmIn, user: CurrentUser, ip: str | None
    ) -> FaqVersionOut:
        """候选复核生效【人工确认点】：唯一会把候选变成版本的入口，且必须人工。"""
        candidate = await self._require_candidate(candidate_id)
        if candidate.status != "pending":
            label = CANDIDATE_STATUS_LABEL.get(candidate.status, candidate.status)
            raise BizException(ErrorCode.FAQ_STATUS_ILLEGAL, f"候选当前为「{label}」，不能再次生效")
        if candidate.proposer_id == user.id:
            raise BizException(ErrorCode.FAQ_SELF_REVIEW, "起草人不能复核自己提交的候选", 403)

        if data.doc_key:
            doc_key = data.doc_key
            version_no = await self.repo.latest_version_no(doc_key)
            if version_no == 0:
                raise BizException(
                    ErrorCode.PARAM_INVALID, f"FAQ 条目 {doc_key} 不存在，请留空以新建条目"
                )
            # 防止"归入既有条目"选错对象：历史上把 Outlook 附件超限归进了共享盘映射，
            # 不同主题共用一个 doc_key，版本历史变成相互覆盖的乱账。用标题关键字重合度
            # 做一道软闸：完全不相关就拒绝，确实要修订请直接编辑那条 FAQ。
            current = await self.repo.get_latest(doc_key)
            if current and not _titles_related(current.title, data.title):
                raise BizException(
                    ErrorCode.PARAM_INVALID,
                    f"标题与既有条目「{current.title}」主题不一致，不能归入；"
                    "请留空新建条目，或用管理端编辑原条目",
                )
            version_no += 1
        else:
            doc_key = f"FAQ-{uuid.uuid4().hex[:12]}"
            version_no = 1

        version = BizFaqVersion(
            doc_key=doc_key,
            version_no=version_no,
            candidate_id=candidate.id,
            # 内容是冻结快照：存复核人修订后的终稿，此后候选再怎么改都不影响已生效版本
            title=data.title,
            content=data.content,
            effective_at=datetime.now(),
            created_by=user.id,
        )
        self.repo.add_version(version)

        candidate.status = "approved"
        candidate.reviewer_id = user.id
        candidate.reviewed_at = datetime.now()
        candidate.review_remark = data.remark

        await op_log_service.record(
            self.db,
            user,
            module="faq",
            action="confirm",
            target=f"faq:{doc_key}#v{version_no}",
            detail={"candidate_id": candidate.id, "title": data.title[:100]},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(version)
        return await self._version_out(version)

    async def reject(
        self, candidate_id: int, data: FaqRejectIn, user: CurrentUser, ip: str | None
    ) -> FaqCandidateOut:
        candidate = await self._require_candidate(candidate_id)
        if candidate.status != "pending":
            raise BizException(ErrorCode.FAQ_STATUS_ILLEGAL, "候选已复核过，不能重复操作")
        if candidate.proposer_id == user.id:
            raise BizException(ErrorCode.FAQ_SELF_REVIEW, "起草人不能复核自己提交的候选", 403)

        candidate.status = "rejected"
        candidate.reviewer_id = user.id
        candidate.reviewed_at = datetime.now()
        candidate.review_remark = data.remark
        await op_log_service.record(
            self.db,
            user,
            module="faq",
            action="reject",
            target=f"faq-candidate:{candidate.id}",
            detail={"remark": data.remark[:200]},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(candidate)
        return await self._candidate_out(candidate)

    # ------------------------------------------------------------------ 内部
    async def _require_candidate(self, candidate_id: int) -> BizFaqCandidate:
        candidate = await self.repo.get_candidate(candidate_id)
        if candidate is None or candidate.is_deleted == 1:
            raise BizException(ErrorCode.FAQ_NOT_FOUND, "FAQ 候选不存在", 404)
        return candidate

    async def _require_version(self, doc_key: str, version_no: int) -> BizFaqVersion:
        version = await self.repo.get_version(doc_key, version_no)
        if version is None:
            raise BizException(ErrorCode.FAQ_NOT_FOUND, f"版本不存在：{doc_key} v{version_no}", 404)
        return version
