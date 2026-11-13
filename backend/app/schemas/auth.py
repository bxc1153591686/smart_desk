"""认证相关出入参。

密码字段一律用 `SecretStr`? —— 不用。SecretStr 会让日志里的报错变成 `**********`，
排查"前端传了空密码"这类问题时反而看不到；这里靠"永不回显密码"来保证安全：
出参模型里根本没有 password 字段。
"""

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.user import UserProfileOut


class LoginIn(BaseModel):
    username: str = Field(min_length=2, max_length=50, description="登录名")
    password: str = Field(min_length=6, max_length=72, description="密码")


class RegisterIn(BaseModel):
    username: str = Field(min_length=2, max_length=50, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=72, description="至少 8 位")
    name: str = Field(min_length=1, max_length=50)
    employee_no: str | None = Field(default=None, max_length=32)
    campus: str | None = Field(default=None, max_length=32)


class RefreshIn(BaseModel):
    refresh_token: str = Field(description="登录时下发的 refresh_token")


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="access_token 剩余秒数")
    user: UserProfileOut

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "access_token": "eyJhbGciOi...",
                "refresh_token": "eyJhbGciOi...",
                "token_type": "bearer",
                "expires_in": 1800,
                "user": {"id": 1, "username": "admin", "name": "管*员", "role_code": "admin"},
            }
        }
    )
