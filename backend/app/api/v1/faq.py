"""FAQ 接口：候选起草/复核生效 + 版本库与对比。

权限三条（对应种子矩阵）：
- faq:propose → 起草候选（一线/二线/主管）；Agent 整理的草稿落库也走这里
- faq:confirm → 复核生效/驳回（主管/admin，服务方质量把关人；二线只有起草权）
- faq:manage → 常见问题库手工增删改（主管/admin）；主管复核时可顺手修正生效条目
「自己提的候选自己批」在 Service 层还有第二道校验（proposer != reviewer）：
矩阵只是第一道，不能把红线全押在种子数据上。
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.core.deps import (
    CurrentUser,
    DbSession,
    require_any_permission,
    require_permission,
)
from app.core.response import ApiResponse, PageResult
from app.schemas.faq import (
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
from app.services.faq_service import FaqService
from app.utils.pagination import PageDep
from app.utils.request import client_ip

router = APIRouter(prefix="/faq", tags=["FAQ"])

CanPropose = Annotated[CurrentUser, Depends(require_permission("faq:propose"))]
CanConfirm = Annotated[CurrentUser, Depends(require_permission("faq:confirm"))]
CanManage = Annotated[CurrentUser, Depends(require_permission("faq:manage"))]
# 读候选：起草人（faq:propose）也要能追踪自己候选的状态与驳回意见，
# 否则"一线/二线起草、主管复核"的链路里起草人提交后两眼一抹黑。
CanReadCandidate = Annotated[
    CurrentUser, Depends(require_any_permission("faq:confirm", "faq:propose"))
]


@router.get("/candidates", summary="FAQ 候选分页列表")
async def list_candidates(
    db: DbSession,
    user: CanReadCandidate,
    page: PageDep,
    status: Annotated[Literal["pending", "approved", "rejected"] | None, Query()] = None,
    keyword: Annotated[str | None, Query(description="标题或内容模糊")] = None,
) -> ApiResponse[PageResult[FaqCandidateOut]]:
    # 主管看全部；只有起草权的人只看自己起草的
    scope = None if user.has("faq:confirm") else user.id
    items, total = await FaqService(db).list_candidates(
        offset=page.offset, limit=page.limit, status=status, keyword=keyword, proposer_id=scope
    )
    return ApiResponse.ok(
        PageResult(items=items, total=total, page=page.page, page_size=page.page_size)
    )


@router.post("/candidates", summary="起草 FAQ 候选（人工）")
async def propose_candidate(
    data: FaqCandidateCreateIn, db: DbSession, user: CanPropose, request: Request
) -> ApiResponse[FaqCandidateOut]:
    return ApiResponse.ok(await FaqService(db).propose(data, user, client_ip(request)))


@router.get("/candidates/{candidate_id}", summary="候选详情")
async def get_candidate(
    candidate_id: int, db: DbSession, user: CanReadCandidate
) -> ApiResponse[FaqCandidateOut]:
    svc = FaqService(db)
    candidate = await svc._require_candidate(candidate_id)
    # 只有起草权的人不能看别人起草的候选；主管不受限
    if not user.has("faq:confirm") and candidate.proposer_id != user.id:
        from app.core.exceptions import BizException, ErrorCode

        raise BizException(ErrorCode.FORBIDDEN, "只能查看自己起草的候选", 403)
    return ApiResponse.ok(await svc._candidate_out(candidate))


@router.post("/candidates/{candidate_id}/confirm", summary="候选复核生效【人工确认点】")
async def confirm_candidate(
    candidate_id: int,
    data: FaqConfirmIn,
    db: DbSession,
    user: CanConfirm,
    request: Request,
) -> ApiResponse[FaqVersionOut]:
    return ApiResponse.ok(
        await FaqService(db).confirm(candidate_id, data, user, client_ip(request))
    )


@router.post("/candidates/{candidate_id}/reject", summary="驳回候选")
async def reject_candidate(
    candidate_id: int, data: FaqRejectIn, db: DbSession, user: CanConfirm, request: Request
) -> ApiResponse[FaqCandidateOut]:
    return ApiResponse.ok(await FaqService(db).reject(candidate_id, data, user, client_ip(request)))


@router.get("/entries", summary="版本库条目（每个 doc_key 的现行版本）")
async def list_entries(
    db: DbSession,
    _: CanConfirm,
    page: PageDep,
    keyword: Annotated[str | None, Query(description="标题模糊")] = None,
) -> ApiResponse[PageResult[FaqEntryOut]]:
    items, total = await FaqService(db).list_entries(
        offset=page.offset, limit=page.limit, keyword=keyword
    )
    return ApiResponse.ok(
        PageResult(items=items, total=total, page=page.page, page_size=page.page_size)
    )


@router.post("/entries", summary="管理员/主管手工新增 FAQ（直接生效，不走复核）")
async def create_entry(
    data: FaqEntryCreateIn, db: DbSession, user: CanManage, request: Request
) -> ApiResponse[FaqEntryOut]:
    return ApiResponse.ok(await FaqService(db).create_entry(data, user, client_ip(request)))


@router.put("/entries/{doc_key}", summary="管理员/主管编辑 FAQ（生成新版本）")
async def update_entry(
    doc_key: str,
    data: FaqEntryUpdateIn,
    db: DbSession,
    user: CanManage,
    request: Request,
) -> ApiResponse[FaqEntryOut]:
    return ApiResponse.ok(
        await FaqService(db).update_entry(doc_key, data, user, client_ip(request))
    )


@router.delete("/entries/{doc_key}", summary="管理员/主管下架 FAQ（软删全部版本）")
async def offline_entry(
    doc_key: str, db: DbSession, user: CanManage, request: Request
) -> ApiResponse[int]:
    return ApiResponse.ok(await FaqService(db).offline_entry(doc_key, user, client_ip(request)))


@router.get("/versions", summary="某条目的全部版本（倒序）")
async def list_versions(
    db: DbSession, _: CanConfirm, doc_key: Annotated[str, Query(min_length=1, max_length=64)]
) -> ApiResponse[list[FaqVersionOut]]:
    return ApiResponse.ok(await FaqService(db).list_versions(doc_key))


@router.get("/versions/compare", summary="版本对比（unified diff）")
async def compare_versions(
    db: DbSession,
    _: CanConfirm,
    doc_key: Annotated[str, Query(min_length=1, max_length=64)],
    base: Annotated[int, Query(ge=1, description="基准版本号")],
    target: Annotated[int, Query(ge=1, description="对比版本号")],
) -> ApiResponse[FaqVersionDiffOut]:
    return ApiResponse.ok(await FaqService(db).compare(doc_key, base, target))
