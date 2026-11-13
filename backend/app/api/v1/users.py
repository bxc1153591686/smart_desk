"""用户管理接口（三套必做 CRUD 之一）。

权限点统一 system:user；本人相关接口放 /auth 下，不在这里开口子。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.response import ApiResponse, PageResult
from app.schemas.user import PasswordResetIn, UserCreateIn, UserOut, UserUpdateIn
from app.services.user_service import UserService
from app.utils.pagination import PageDep
from app.utils.request import client_ip

router = APIRouter(prefix="/users", tags=["用户管理"])

# 权限依赖声明在模块级：每个写接口都要用，重复写 Depends(...) 容易漏
RequireUserAdmin = Annotated[CurrentUser, Depends(require_permission("system:user"))]


@router.get("", summary="用户分页列表", response_model=ApiResponse[PageResult[UserOut]])
async def list_users(
    db: DbSession,
    _: RequireUserAdmin,
    page: PageDep,
    keyword: Annotated[str | None, Query(description="登录名/姓名/工号模糊")] = None,
    role_id: Annotated[int | None, Query(description="按角色筛选")] = None,
    status: Annotated[int | None, Query(ge=0, le=1, description="1 启用 0 停用")] = None,
) -> ApiResponse[PageResult[UserOut]]:
    items, total = await UserService(db).list_users(
        offset=page.offset,
        limit=page.limit,
        keyword=keyword,
        role_id=role_id,
        status=status,
    )
    return ApiResponse.ok(
        PageResult(items=items, total=total, page=page.page, page_size=page.page_size)
    )


@router.get("/{user_id}", summary="用户详情")
async def get_user(user_id: int, db: DbSession, _: RequireUserAdmin) -> ApiResponse[UserOut]:
    return ApiResponse.ok(await UserService(db).get_user(user_id))


@router.post("", summary="新增用户")
async def create_user(
    data: UserCreateIn, db: DbSession, operator: RequireUserAdmin, request: Request
) -> ApiResponse[UserOut]:
    return ApiResponse.ok(await UserService(db).create(data, operator, client_ip(request)))


@router.put("/{user_id}", summary="修改用户")
async def update_user(
    user_id: int,
    data: UserUpdateIn,
    db: DbSession,
    operator: RequireUserAdmin,
    request: Request,
) -> ApiResponse[UserOut]:
    return ApiResponse.ok(await UserService(db).update(user_id, data, operator, client_ip(request)))


@router.delete("/{user_id}", summary="删除用户（软删）")
async def delete_user(
    user_id: int, db: DbSession, operator: RequireUserAdmin, request: Request
) -> ApiResponse[None]:
    await UserService(db).delete(user_id, operator, client_ip(request))
    return ApiResponse.ok(msg="已删除")


@router.post("/{user_id}/reset-password", summary="管理员重置密码")
async def reset_password(
    user_id: int,
    data: PasswordResetIn,
    db: DbSession,
    operator: RequireUserAdmin,
    request: Request,
) -> ApiResponse[None]:
    await UserService(db).reset_password(user_id, data.new_password, operator, client_ip(request))
    return ApiResponse.ok(msg="密码已重置")
