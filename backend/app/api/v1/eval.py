"""问答评估接口：用例管理 + 批量运行 + 人工判定 + 统计。

只有 `eval:run` 一个权限码（种子矩阵就是这么给的：主管/二线/admin），
所以查、改、跑都挂同一个权限；不给查看单独开口子，避免"能看不能跑"的半个角色。
"""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import Response

from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.response import ApiResponse, PageResult
from app.schemas.eval import (
    EvalCaseIn,
    EvalCaseOut,
    EvalCompareOut,
    EvalJudgeIn,
    EvalRunIn,
    EvalRunInfoOut,
    EvalRunOut,
    EvalStatsOut,
)
from app.services.eval_service import EvalService
from app.utils.pagination import PageDep
from app.utils.request import client_ip

router = APIRouter(prefix="/eval", tags=["问答评估"])

CanRun = Annotated[CurrentUser, Depends(require_permission("eval:run"))]


@router.get("/cases", summary="用例列表（含最近一次运行速览）")
async def list_cases(
    db: DbSession,
    _: CanRun,
    page: PageDep,
    keyword: Annotated[str | None, Query(description="问题关键词")] = None,
    category: Annotated[str | None, Query(description="直答/改写/资料外")] = None,
    enabled: Annotated[int | None, Query(ge=0, le=1)] = None,
) -> ApiResponse[PageResult[EvalCaseOut]]:
    items, total = await EvalService(db).list_cases(
        offset=page.offset, limit=page.limit, keyword=keyword, category=category, enabled=enabled
    )
    return ApiResponse.ok(page.wrap(items, total))


@router.post("/cases", summary="新增用例")
async def create_case(
    db: DbSession, user: CanRun, request: Request, data: EvalCaseIn
) -> ApiResponse[EvalCaseOut]:
    return ApiResponse.ok(await EvalService(db).create_case(data, user, client_ip(request)))


@router.put("/cases/{case_id}", summary="编辑用例")
async def update_case(
    db: DbSession,
    user: CanRun,
    request: Request,
    data: EvalCaseIn,
    case_id: Annotated[int, Path(ge=1)],
) -> ApiResponse[EvalCaseOut]:
    return ApiResponse.ok(
        await EvalService(db).update_case(case_id, data, user, client_ip(request))
    )


@router.delete("/cases/{case_id}", summary="删除用例（保留历史运行）")
async def delete_case(
    db: DbSession,
    user: CanRun,
    request: Request,
    case_id: Annotated[int, Path(ge=1)],
) -> ApiResponse[None]:
    await EvalService(db).delete_case(case_id, user, client_ip(request))
    return ApiResponse.ok(None, "用例已删除")


@router.post("/run", summary="运行用例（不传 case_ids 即全部启用）")
async def run_cases(
    db: DbSession, user: CanRun, request: Request, data: EvalRunIn
) -> ApiResponse[EvalRunOut]:
    # 同步执行：10 条约 30 秒，串行是为了避开模型限流（见 eval_service 顶部说明）
    return ApiResponse.ok(await EvalService(db).run(data, user, client_ip(request)))


@router.get("/runs/{run_name}", summary="按运行名称查看结果")
async def run_detail(
    db: DbSession, _: CanRun, run_name: Annotated[str, Path(max_length=64)]
) -> ApiResponse[EvalRunOut]:
    return ApiResponse.ok(await EvalService(db).run_detail(run_name))


@router.get("/runs/{run_name}/export", summary="导出本次评估结果（CSV，Excel 可直接打开）")
async def export_csv(
    db: DbSession, _: CanRun, run_name: Annotated[str, Path(max_length=64)]
) -> Response:
    content = await EvalService(db).export_csv(run_name)
    # 文件名只保留 ASCII：中文名在 Content-Disposition 里跨浏览器/Excel 容易乱码，
    # 运行名本身仍原样写在 CSV 第一行，不丢信息。
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", run_name).strip("_")[:40] or "run"
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="eval-{safe}.csv"'},
    )


@router.get("/runs", summary="最近运行批次（含本次参数，用于挑选对比）")
async def list_runs(
    db: DbSession,
    _: CanRun,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ApiResponse[list[EvalRunInfoOut]]:
    # /runs 必须写在 /runs/{run_name} 之前？不必——两者路径不同，/runs 不会被吞。
    # 但 /agents 那套的教训是：静态路径一旦被写成 /{id}/xxx 的形式就会被动态段吃掉，
    # 这里保持"先注册 /runs，再注册带参数的具体动作"的顺序，避免以后加 /runs/{x} 时踩坑。
    return ApiResponse.ok(await EvalService(db).list_runs(limit))


@router.get("/compare", summary="多批运行逐条对比（换参数后哪条变好/变坏）")
async def compare(
    db: DbSession,
    _: CanRun,
    names: Annotated[list[str], Query(min_length=1, description="运行名称，至少两个")],
) -> ApiResponse[EvalCompareOut]:
    return ApiResponse.ok(await EvalService(db).compare(names))


@router.post("/runs/{run_id}/judge", summary="人工判定单条结果")
async def judge(
    db: DbSession,
    user: CanRun,
    data: EvalJudgeIn,
    run_id: Annotated[int, Path(ge=1)],
) -> ApiResponse[EvalRunOut]:
    return ApiResponse.ok(await EvalService(db).judge(run_id, data, user))


@router.get("/stats", summary="评估概览（最近一次运行口径）")
async def stats(db: DbSession, _: CanRun) -> ApiResponse[EvalStatsOut]:
    return ApiResponse.ok(await EvalService(db).stats())
