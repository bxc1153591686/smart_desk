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
    FaqEntryOut,
    FaqRejectIn,
    FaqVersionDiffOut,
    FaqVersionOut,
)
from app.services import op_log_service
from app.utils.desensitize import mask_name
from app.utils.diff import unified_diff_lines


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
        self, *, offset: int, limit: int, status: str | None, keyword: str | None
    ) -> tuple[list[FaqCandidateOut], int]:
        rows, total = await self.repo.list_candidates(
            offset=offset, limit=limit, status=status, keyword=keyword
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
