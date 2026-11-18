"""工单接口：分派台 + 二线复核。

权限划分刻意做成两条：
- ticket:assign → 分派台（创建/推荐/采纳/改派/批量确认）
- ticket:review → 二线复核（有效性回填）
- start/reply/submit-review → assign 或 review 都可以；二线只有 review 也要能处理指派给自己的工单
一线只有 assign、二线只有 review（见种子矩阵），所以"自己提的候选自己批"在接口层就不成立。
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response

from app.core.deps import CurrentUser, DbSession, require_any_permission, require_permission
from app.core.exceptions import BizException, ErrorCode
from app.core.response import ApiResponse, PageResult
from app.schemas.ticket import (
    AdoptIn,
    AssigneeOut,
    BatchConfirmIn,
    BatchOut,
    EffectivenessIn,
    RecommendOut,
    RedirectIn,
    ReplyIn,
    TicketCreateIn,
    TicketDetailOut,
    TicketImportCheckResult,
    TicketImportResult,
    TicketOut,
    TicketStatsOut,
    TicketUpdateIn,
)
from app.services.ticket_service import TicketService
from app.utils.pagination import PageDep
from app.utils.request import client_ip
from app.utils.ticket_import import parse_ticket_file

router = APIRouter(prefix="/tickets", tags=["工单"])

CanView = Annotated[CurrentUser, Depends(require_permission("ticket:view"))]
CanAssign = Annotated[CurrentUser, Depends(require_permission("ticket:assign"))]
CanReview = Annotated[CurrentUser, Depends(require_permission("ticket:review"))]
# 处理已指派工单：一线/主管靠 ticket:assign，二线靠 ticket:review。
# 归属校验在 Service 里做，避免二线借 review 权限改派给别人的单。
CanProcess = Annotated[
    CurrentUser, Depends(require_any_permission("ticket:assign", "ticket:review"))
]
# 错分回退：二线靠受限的 ticket:redirect，一线/主管靠 ticket:assign。
# 不给二线完整 assign，避免它顺手采纳/批量确认权限类单。
CanRedirect = Annotated[
    CurrentUser, Depends(require_any_permission("ticket:assign", "ticket:redirect"))
]


@router.get("", summary="工单分页列表")
async def list_tickets(
    db: DbSession,
    user: CanView,
    page: PageDep,
    status: Annotated[str | None, Query(description="pending/assigned/…")] = None,
    group_code: Annotated[str | None, Query(description="专业组编码")] = None,
    keyword: Annotated[str | None, Query(description="标题或工单号模糊")] = None,
    is_permission: Annotated[int | None, Query(ge=0, le=1)] = None,
    campus: Annotated[str | None, Query()] = None,
    batch_id: Annotated[int | None, Query()] = None,
    assignee_id: Annotated[
        int | None, Query(description="按处理人过滤（二线待处理队列用）")
    ] = None,
    redirected: Annotated[int | None, Query(ge=0, le=1, description="只看/排除错分退回单")] = None,
) -> ApiResponse[PageResult[TicketOut]]:
    items, total = await TicketService(db).list_tickets(
        viewer=user,
        offset=page.offset,
        limit=page.limit,
        status=status,
        group_code=group_code,
        keyword=keyword,
        is_permission=is_permission,
        campus=campus,
        batch_id=batch_id,
        assignee_id=assignee_id,
        redirected=redirected,
    )
    return ApiResponse.ok(
        PageResult(items=items, total=total, page=page.page, page_size=page.page_size)
    )


@router.get("/stats", summary="分派台顶部统计")
async def stats(db: DbSession, _: CanView) -> ApiResponse[TicketStatsOut]:
    return ApiResponse.ok(await TicketService(db).stats())


@router.get("/batches", summary="同源批次列表")
async def list_batches(
    db: DbSession,
    _: CanAssign,
    status: Annotated[Literal["candidate", "confirmed", "dismissed"] | None, Query()] = None,
) -> ApiResponse[list[BatchOut]]:
    return ApiResponse.ok(await TicketService(db).list_batches(status))


@router.post("/batches/scan", summary="扫描同源批次（只产候选，不自动合并）")
async def scan_batches(
    db: DbSession, user: CanAssign, request: Request
) -> ApiResponse[list[BatchOut]]:
    return ApiResponse.ok(await TicketService(db).scan_batches(user, client_ip(request)))


@router.post("/batches/confirm", summary="批量合并确认【人工确认点】")
async def confirm_batch(
    data: BatchConfirmIn, db: DbSession, user: CanAssign, request: Request
) -> ApiResponse[BatchOut]:
    return ApiResponse.ok(await TicketService(db).confirm_batch(data, user, client_ip(request)))


@router.get("/import/template", summary="下载工单导入模板（CSV）")
async def download_import_template(_: CanAssign) -> Response:
    """表头同时给中英文，用户照着填即可；BOM 让 Excel 直接认中文不乱码。"""
    content = "\ufeff标题,描述,专业组,园区\n打印机又坏了,前台打印机卡纸,desk,总部园区\n"
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ticket-import-template.csv"'},
    )


@router.post("/import/check", summary="导入前查重（只查不写）")
async def check_ticket_import(
    file: Annotated[UploadFile, File(description="CSV 或 XLSX 文件")],
    db: DbSession,
    _: CanAssign,
) -> ApiResponse["TicketImportCheckResult"]:
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise BizException(ErrorCode.PARAM_INVALID, "文件超过 5MB，请拆分后重试")
    rows = parse_ticket_file(data, file.filename or "")
    return ApiResponse.ok(await TicketService(db).check_import(rows))


@router.post("/import", summary="批量导入工单（CSV/Excel，人工确认点）")
async def import_tickets(
    file: Annotated[UploadFile, File(description="CSV 或 XLSX 文件")],
    db: DbSession,
    user: CanAssign,
    request: Request,
) -> ApiResponse[TicketImportResult]:
    data = await file.read()
    # 5MB 上限：500 行文本远用不到这么多，挡住误传的整本工作簿拖慢请求
    if len(data) > 5 * 1024 * 1024:
        from app.core.exceptions import BizException, ErrorCode

        raise BizException(ErrorCode.PARAM_INVALID, "文件超过 5MB，请拆分后重试")
    rows = parse_ticket_file(data, file.filename or "")
    return ApiResponse.ok(await TicketService(db).import_tickets(rows, user, client_ip(request)))


@router.get("/assignees", summary="可指派人员（分派台选人用）")
async def list_assignees(
    db: DbSession,
    _: CanAssign,
    role_code: Annotated[str | None, Query(description="限定角色，如 secondline")] = None,
    group_code: Annotated[str | None, Query(description="按专业组过滤二线（expert_group）")] = None,
) -> ApiResponse[list[AssigneeOut]]:
    return ApiResponse.ok(await TicketService(db).assignees(role_code, group_code=group_code))


@router.get("/{ticket_id}", summary="工单详情（含事件流）")
async def get_ticket(ticket_id: int, db: DbSession, _: CanView) -> ApiResponse[TicketDetailOut]:
    return ApiResponse.ok(await TicketService(db).get_ticket(ticket_id))


@router.post("", summary="新建工单（一线代录）")
async def create_ticket(
    data: TicketCreateIn, db: DbSession, user: CanAssign, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(await TicketService(db).create(data, user, client_ip(request)))


@router.put("/{ticket_id}", summary="修改工单（仅未分派/已分派）")
async def update_ticket(
    ticket_id: int,
    data: TicketUpdateIn,
    db: DbSession,
    user: CanAssign,
    request: Request,
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(await TicketService(db).update(ticket_id, data, user, client_ip(request)))


@router.post("/{ticket_id}/recommend", summary="分派建议（规则基线 + 历史方案）")
async def recommend(
    ticket_id: int, db: DbSession, user: CanAssign, request: Request
) -> ApiResponse[RecommendOut]:
    return ApiResponse.ok(await TicketService(db).recommend(ticket_id, user, client_ip(request)))


@router.post("/{ticket_id}/adopt", summary="采纳 / 改派【人工确认点】")
async def adopt(
    ticket_id: int, data: AdoptIn, db: DbSession, user: CanAssign, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(await TicketService(db).adopt(ticket_id, data, user, client_ip(request)))


@router.post("/{ticket_id}/redirect", summary="错分回退（二线判错退回待分派池）")
async def redirect_ticket(
    ticket_id: int, data: RedirectIn, db: DbSession, user: CanRedirect, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(
        await TicketService(db).redirect(ticket_id, data, user, client_ip(request))
    )


@router.post("/{ticket_id}/start", summary="开始处理")
async def start(
    ticket_id: int, db: DbSession, user: CanProcess, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(await TicketService(db).start(ticket_id, user, client_ip(request)))


@router.post("/{ticket_id}/reply", summary="按历史方案回复")
async def reply(
    ticket_id: int, data: ReplyIn, db: DbSession, user: CanProcess, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(await TicketService(db).reply(ticket_id, data, user, client_ip(request)))


@router.post("/{ticket_id}/submit-review", summary="提交二线复核")
async def submit_review(
    ticket_id: int, db: DbSession, user: CanProcess, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(
        await TicketService(db).submit_review(ticket_id, user, client_ip(request))
    )


@router.post("/{ticket_id}/effectiveness", summary="二线有效性回填【人工确认点】")
async def effectiveness(
    ticket_id: int, data: EffectivenessIn, db: DbSession, user: CanReview, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(
        await TicketService(db).effectiveness(ticket_id, data, user, client_ip(request))
    )
