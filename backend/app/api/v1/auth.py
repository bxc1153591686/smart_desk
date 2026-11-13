"""认证接口：登录 / 注册 / 刷新 / 当前用户 / 本人改密。

路由层只做三件事：取参数、调 Service、包 ApiResponse。任何业务判断都不写在这里。
"""

from fastapi import APIRouter, Request

from app.core.deps import CurrentUserDep, DbSession
from app.core.response import ApiResponse
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenOut
from app.schemas.user import PasswordChangeIn, UserProfileOut
from app.services.auth_service import AuthService
from app.services.user_service import UserService
from app.utils.request import client_ip

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/login", summary="登录")
async def login(data: LoginIn, db: DbSession, request: Request) -> ApiResponse[TokenOut]:
    return ApiResponse.ok(await AuthService(db).login(data, client_ip(request)))


@router.post("/register", summary="注册（默认只读角色）")
async def register(data: RegisterIn, db: DbSession, request: Request) -> ApiResponse[TokenOut]:
    return ApiResponse.ok(await AuthService(db).register(data, client_ip(request)))


@router.post("/refresh", summary="刷新令牌")
async def refresh(data: RefreshIn, db: DbSession) -> ApiResponse[TokenOut]:
    return ApiResponse.ok(await AuthService(db).refresh(data.refresh_token))


@router.get("/me", summary="当前登录用户")
async def me(db: DbSession, user: CurrentUserDep) -> ApiResponse[UserProfileOut]:
    # 刷新页面后前端靠这个接口恢复侧边栏与按钮级权限，不依赖 localStorage 里的旧快照
    return ApiResponse.ok(await AuthService(db).profile(user))


@router.post("/change-password", summary="修改本人密码")
async def change_password(
    data: PasswordChangeIn, db: DbSession, user: CurrentUserDep, request: Request
) -> ApiResponse[None]:
    await UserService(db).change_password(
        user, data.old_password, data.new_password, client_ip(request)
    )
    return ApiResponse.ok(msg="密码已修改，请重新登录")
