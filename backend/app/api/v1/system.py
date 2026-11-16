"""系统管理接口：角色权限矩阵、数据字典、操作日志。

读接口只要求登录（前端用户表单要拿角色下拉、工单页要拿专业组下拉）；
写接口一律要求对应权限码，且全部进审计。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.core.deps import CurrentUser, CurrentUserDep, DbSession, require_permission
from app.core.response import ApiResponse, PageResult
from app.schemas.system import (
    DictIn,
    DictOut,
    DictUpdateIn,
    OpLogModuleOut,
    OpLogOut,
    PermissionOut,
    RoleOut,
    RolePermissionIn,
    RolePermissionOut,
)
from app.services.system_service import SystemService
from app.utils.pagination import PageDep
from app.utils.request import client_ip

router = APIRouter(prefix="/system", tags=["系统管理"])

RequireRoleAdmin = Annotated[CurrentUser, Depends(require_permission("system:role"))]
RequireDictAdmin = Annotated[CurrentUser, Depends(require_permission("system:dict"))]
RequireLogView = Annotated[CurrentUser, Depends(require_permission("system:log"))]


@router.get("/roles", summary="角色列表（含权限码与人数）")
async def list_roles(db: DbSession, _: CurrentUserDep) -> ApiResponse[list[RoleOut]]:
    return ApiResponse.ok(await SystemService(db).list_roles())


@router.get("/permissions", summary="权限码全集（按模块排序）")
async def list_permissions(db: DbSession, _: CurrentUserDep) -> ApiResponse[list[PermissionOut]]:
    return ApiResponse.ok(await SystemService(db).list_permissions())


@router.get("/roles/{role_id}/permissions", summary="角色已有权限")
async def get_role_permissions(
    role_id: int, db: DbSession, _: CurrentUserDep
) -> ApiResponse[RolePermissionOut]:
    return ApiResponse.ok(await SystemService(db).get_role_permissions(role_id))


@router.put("/roles/{role_id}/permissions", summary="保存权限矩阵（重新登录生效）")
async def set_role_permissions(
    role_id: int,
    data: RolePermissionIn,
    db: DbSession,
    operator: RequireRoleAdmin,
    request: Request,
) -> ApiResponse[RolePermissionOut]:
    return ApiResponse.ok(
        await SystemService(db).set_role_permissions(
            role_id, data.permission_ids, operator, client_ip(request)
        )
    )


@router.get("/dicts", summary="字典列表（可按类型过滤）")
async def list_dicts(
    db: DbSession,
    _: CurrentUserDep,
    dict_type: Annotated[str | None, Query(description="如 ticket_group")] = None,
) -> ApiResponse[list[DictOut]]:
    return ApiResponse.ok(await SystemService(db).list_dicts(dict_type))


@router.post("/dicts", summary="新增字典项")
async def create_dict(
    data: DictIn, db: DbSession, operator: RequireDictAdmin, request: Request
) -> ApiResponse[DictOut]:
    return ApiResponse.ok(await SystemService(db).create_dict(data, operator, client_ip(request)))


@router.put("/dicts/{item_id}", summary="修改字典项")
async def update_dict(
    item_id: int,
    data: DictUpdateIn,
    db: DbSession,
    operator: RequireDictAdmin,
    request: Request,
) -> ApiResponse[DictOut]:
    return ApiResponse.ok(
        await SystemService(db).update_dict(item_id, data, operator, client_ip(request))
    )


@router.delete("/dicts/{item_id}", summary="删除字典项（软删）")
async def delete_dict(
    item_id: int, db: DbSession, operator: RequireDictAdmin, request: Request
) -> ApiResponse[None]:
    await SystemService(db).delete_dict(item_id, operator, client_ip(request))
    return ApiResponse.ok(msg="已删除")


@router.get("/logs", summary="操作日志分页")
async def list_logs(
    db: DbSession,
    _: RequireLogView,
    page: PageDep,
    module: Annotated[str | None, Query(description="模块，如 system:user")] = None,
    username: Annotated[str | None, Query(description="操作人登录名模糊")] = None,
) -> ApiResponse[PageResult[OpLogOut]]:
    items, total = await SystemService(db).list_logs(
        offset=page.offset, limit=page.limit, module=module, username=username
    )
    return ApiResponse.ok(
        PageResult(items=items, total=total, page=page.page, page_size=page.page_size)
    )


@router.get("/logs/modules", summary="日志模块下拉（含每个模块的条数）")
async def list_log_modules(db: DbSession, _: RequireLogView) -> ApiResponse[list[OpLogModuleOut]]:
    return ApiResponse.ok(await SystemService(db).list_log_modules())
