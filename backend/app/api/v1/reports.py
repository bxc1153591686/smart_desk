"""运营周报接口：生成（异步）、历史分页、详情轮询。

权限两条：
- report:view     → 看周报页与历史期次（主管 / 管理员）
- report:generate → 点「生成周报」（主管 / 管理员）

为什么不用 agent:run 兼做权限：一线、二线都有 agent:run（他们要在运行台跑分派建议），
拿它当周报权限等于把"组间错分归因"摊给被评价的组看，口径立刻失真。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.exceptions import BizException, ErrorCode
from app.core.response import ApiResponse, PageResult
from app.models.report import BizWeeklyReport
from app.schemas.report import WeeklyReportListItem, WeeklyReportOut
from app.services.report_service import ReportService
from app.utils.pagination import PageDep

router = APIRouter(prefix="/reports", tags=["运营周报"])

CanView = Annotated[CurrentUser, Depends(require_permission("report:view"))]
CanGenerate = Annotated[CurrentUser, Depends(require_permission("report:generate"))]


def _item(row: BizWeeklyReport) -> WeeklyReportListItem:
    return WeeklyReportListItem(
        id=row.id,
        days=row.days,
        period_start=row.period_start,
        period_end=row.period_end,
        status=row.status,
        note=row.note,
        model=row.model,
        cost_ms=row.cost_ms,
        generated_by_name=row.generated_by_name,
        create_at=row.create_at,
    )


@router.post("", summary="生成周报（异步：立刻返回 generating，前端轮询详情）")
async def create_report(
    db: DbSession,
    user: CanGenerate,
    days: Annotated[
        int, Query(ge=1, le=90, description="统计窗口天数，页面提供 7 / 30")
    ] = 7,
) -> ApiResponse[WeeklyReportOut]:
    return ApiResponse.ok(await ReportService(db).generate(days, user))


@router.get("", summary="周报历史分页（不含正文，够画期次列表）")
async def list_reports(
    db: DbSession,
    _: CanView,
    page: PageDep,
) -> ApiResponse[PageResult[WeeklyReportListItem]]:
    items, total = await ReportService(db).list(offset=page.offset, limit=page.limit)
    return ApiResponse.ok(page.wrap([_item(row) for row in items], total))


@router.get("/{report_id}", summary="周报详情（生成中轮询这个接口）")
async def get_report(db: DbSession, _: CanView, report_id: int) -> ApiResponse[WeeklyReportOut]:
    report = await ReportService(db).get(report_id)
    if report is None:
        raise BizException(ErrorCode.REPORT_NOT_FOUND, "周报不存在", 404)
    return ApiResponse.ok(
        WeeklyReportOut(
            **_item(report).model_dump(),
            content=report.content,
            findings=report.findings,
            exec_id=report.exec_id,
        )
    )
