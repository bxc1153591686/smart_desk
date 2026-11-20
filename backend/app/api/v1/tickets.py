"""工单接口：分派台 + 二线处理 + 报单人验收。

权限划分（四类角色）：
- ticket:submit  → 报单人提交工单（reporter_id 强制绑本人）
- ticket:assign  → 一线分派台（推荐/采纳/改派/批量确认）
- ticket:review  → 二线处理指派给自己的工单（回复后直接进入待报单人确认）
- ticket:confirm → 报单人验收本人工单（有效关单 / 无效带反馈退回原处理人）
- start/reply → assign 或 review 都可以；归属校验在 Service 层做。

验收权：报单人只能验自己的单（Service 层硬校验 reporter_id == 当前用户）；
管理员可代验任意单，但事件里同时记下报单人与验收人、并标注"代验"，便于追溯。
"提交复核/待复核/二线有效性回填"这一旧环节已移除。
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
    ReplySuggestionOut,
    TicketBrief,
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
CanSubmit = Annotated[CurrentUser, Depends(require_permission("ticket:submit"))]
CanConfirm = Annotated[CurrentUser, Depends(require_permission("ticket:confirm"))]
# 提单与批量导入都只允许报单人/管理员（ticket:submit）：两者都归登录人名下，
# 不给一线"代录"能力。工单归属在 Service 层强制绑 user.id，不靠模板传参。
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
# 可指派人员名单是只读查询：一线分派、二线错分退回填「建议处理人」都要用。
# 不能只挂 ticket:assign——二线没有它，打开错分退回弹窗就会被 403 拦掉。
CanQueryAssignee = Annotated[
    CurrentUser, Depends(require_any_permission("ticket:assign", "ticket:review"))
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
    date_from: Annotated[str | None, Query(description="提单日期起 YYYY-MM-DD（含当天）")] = None,
    date_to: Annotated[str | None, Query(description="提单日期止 YYYY-MM-DD（含当天）")] = None,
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
        date_from=date_from,
        date_to=date_to,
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
async def download_import_template(_: CanSubmit) -> Response:
    """表头同时给中英文，用户照着填即可；BOM 让 Excel 直接认中文不乱码。

    模板不含「报单人账号」列：报单人/管理员导入时工单一律归登录人本人，
    谁导谁验收，不靠表格指定归属，也就不会出现填了不生效的困惑。
    模板也不含「专业组」列：报单阶段不分组，由一线分派时定组。旧模板即使带
    该列也会被解析层丢弃（建单入参已无此字段），不会造成"填了没生效"的错觉。
    """
    content = "\ufeff标题,描述,园区\n打印机又坏了,前台打印机卡纸,总部园区\n"
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ticket-import-template.csv"'},
    )


@router.post("/import/check", summary="导入前查重（只查不写）")
async def check_ticket_import(
    file: Annotated[UploadFile, File(description="CSV 或 XLSX 文件")],
    db: DbSession,
    _: CanSubmit,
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
    user: CanSubmit,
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
    _: CanQueryAssignee,
    role_code: Annotated[str | None, Query(description="限定角色，如 secondline")] = None,
    group_code: Annotated[str | None, Query(description="按专业组过滤二线（expert_group）")] = None,
) -> ApiResponse[list[AssigneeOut]]:
    return ApiResponse.ok(await TicketService(db).assignees(role_code, group_code=group_code))


@router.get("/{ticket_id}", summary="工单详情（含事件流）")
async def get_ticket(ticket_id: int, db: DbSession, _: CanView) -> ApiResponse[TicketDetailOut]:
    return ApiResponse.ok(await TicketService(db).get_ticket(ticket_id))


@router.get("/{ticket_id}/history-replies", summary="同类工单历史回复参考（回复弹窗用）")
async def history_replies(
    ticket_id: int, db: DbSession, user: CanView
) -> ApiResponse[list[TicketBrief]]:
    # 只读参考：不写 recommend 事件，也不改工单状态。
    return ApiResponse.ok(await TicketService(db).history_replies(ticket_id, user))


@router.post("", summary="报单人提交报修单")
async def create_ticket(
    data: TicketCreateIn, db: DbSession, user: CanSubmit, request: Request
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


@router.post("/{ticket_id}/suggest-reply", summary="AI 生成回复草稿（人工确认后才提交）")
async def suggest_reply(
    ticket_id: int, db: DbSession, user: CanProcess
) -> ApiResponse[ReplySuggestionOut]:
    return ApiResponse.ok(await TicketService(db).suggest_reply(ticket_id, user))


@router.post("/{ticket_id}/reply", summary="按历史方案回复")
async def reply(
    ticket_id: int, data: ReplyIn, db: DbSession, user: CanProcess, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(await TicketService(db).reply(ticket_id, data, user, client_ip(request)))


@router.post("/{ticket_id}/confirm", summary="报单人验收【人工确认点】有效关单/无效退回")
async def confirm(
    ticket_id: int, data: EffectivenessIn, db: DbSession, user: CanConfirm, request: Request
) -> ApiResponse[TicketOut]:
    return ApiResponse.ok(
        await TicketService(db).confirm(ticket_id, data, user, client_ip(request))
    )
