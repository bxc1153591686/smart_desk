"""智能体平台接口：编排（列表/详情/启停/提示词）+ 运行 + 运行台记录。

权限分两条：
- `agent:run`    → 看编排详情、试跑、看执行记录（一线也有，他们要用分派推荐）
- `agent:manage` → 改启停与提示词（只有主管/admin）

为什么"看编排"给 agent:run 而不是 agent:manage：运行台要显示"这个智能体绑了哪些工具、
确认点在哪"，看不到工具清单就没法判断它为什么调了某个工具。看得到 ≠ 改得动。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.response import ApiResponse, PageResult
from app.schemas.agent import (
    AgentOut,
    AgentRunIn,
    AgentRunOut,
    AgentRunStatsOut,
    AgentUpdateIn,
    ExecRecordDetailOut,
    ExecRecordOut,
)
from app.services.agent_service import AgentService
from app.utils.pagination import PageDep
from app.utils.request import client_ip

router = APIRouter(prefix="/agents", tags=["智能体平台"])

CanRun = Annotated[CurrentUser, Depends(require_permission("agent:run"))]
CanManage = Annotated[CurrentUser, Depends(require_permission("agent:manage"))]


@router.get("", summary="智能体清单（架构/工具/确认点/启停状态）")
async def list_agents(db: DbSession, _: CanRun) -> ApiResponse[list[AgentOut]]:
    return ApiResponse.ok(await AgentService(db).list_agents())


# 静态路径必须排在 /{agent_id} 之前，否则 exec-records 会被当成 agent_id
@router.get("/exec-records", summary="执行记录分页（运行台）")
async def list_exec_records(
    db: DbSession,
    _: CanRun,
    page: PageDep,
    agent_id: Annotated[str | None, Query(max_length=32)] = None,
    result_status: Annotated[str | None, Query(max_length=20)] = None,
) -> ApiResponse[PageResult[ExecRecordOut]]:
    items, total = await AgentService(db).exec_records(
        offset=page.offset, limit=page.limit, agent_id=agent_id, result_status=result_status
    )
    return ApiResponse.ok(page.wrap(items, total))


@router.get("/exec-records/stats", summary="今日运行统计")
async def exec_stats(db: DbSession, _: CanRun) -> ApiResponse[AgentRunStatsOut]:
    return ApiResponse.ok(await AgentService(db).stats())


@router.get("/exec-records/{exec_id}", summary="执行记录详情（含 span 骨架）")
async def exec_detail(
    db: DbSession, _: CanRun, exec_id: Annotated[int, Path(ge=1)]
) -> ApiResponse[ExecRecordDetailOut]:
    return ApiResponse.ok(await AgentService(db).exec_detail(exec_id))


@router.get("/{agent_id}", summary="智能体详情")
async def get_agent(
    db: DbSession, _: CanRun, agent_id: Annotated[str, Path(max_length=32)]
) -> ApiResponse[AgentOut]:
    return ApiResponse.ok(await AgentService(db).get_agent(agent_id))


@router.put("/{agent_id}", summary="更新启停 / 提示词 / 模型 / 温度")
async def update_agent(
    db: DbSession,
    user: CanManage,
    request: Request,
    data: AgentUpdateIn,
    agent_id: Annotated[str, Path(max_length=32)],
) -> ApiResponse[AgentOut]:
    return ApiResponse.ok(await AgentService(db).update(agent_id, data, user, client_ip(request)))


@router.post("/{agent_id}/run", summary="运行智能体（试跑，写执行记录）")
async def run_agent(
    db: DbSession,
    user: CanRun,
    request: Request,
    data: AgentRunIn,
    agent_id: Annotated[str, Path(max_length=32)],
) -> ApiResponse[AgentRunOut]:
    return ApiResponse.ok(await AgentService(db).run(agent_id, data, user, client_ip(request)))
