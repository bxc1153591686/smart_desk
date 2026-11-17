"""用户出入参。

红线：`name` / `employee_no` 出参必须是脱敏值，转换只在 Service 的 to_out()/to_profile()
里做一次；路由与前端都不允许直接拿 ORM 对象序列化（api_spec.md「出参红线」）。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class UserProfileOut(BaseModel):
    """当前登录人信息：前端登录后渲染侧边栏与按钮级权限用。"""

    id: int
    username: str
    name: str = Field(description="已脱敏")
    role_code: str
    role_name: str
    campus: str | None = None
    expert_group: str | None = Field(default=None, description="二线负责的专业组编码")
    expert_group_name: str | None = Field(default=None, description="专业组中文名")
    perms: list[str] = Field(default_factory=list, description="权限码快照")


class UserOut(BaseModel):
    id: int
    username: str
    name: str = Field(description="已脱敏")
    employee_no: str | None = Field(default=None, description="已脱敏")
    role_id: int
    role_code: str
    role_name: str
    campus: str | None = None
    expert_group: str | None = Field(default=None, description="二线负责的专业组编码")
    status: int = Field(description="1 启用 0 停用")
    last_login_at: datetime | None = None
    create_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UserCreateIn(BaseModel):
    username: str = Field(min_length=2, max_length=50, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=72)
    name: str = Field(min_length=1, max_length=50)
    employee_no: str | None = Field(default=None, max_length=32)
    role_id: int = Field(gt=0)
    campus: str | None = Field(default=None, max_length=32)
    expert_group: str | None = Field(default=None, max_length=32, description="二线负责专业组")
    status: int = Field(default=1, ge=0, le=1)


class UserUpdateIn(BaseModel):
    """全部可选：前端只提交改动字段（PATCH 语义的 PUT，避免"漏传即清空"）。"""

    name: str | None = Field(default=None, min_length=1, max_length=50)
    employee_no: str | None = Field(default=None, max_length=32)
    role_id: int | None = Field(default=None, gt=0)
    campus: str | None = Field(default=None, max_length=32)
    expert_group: str | None = Field(default=None, max_length=32, description="二线负责专业组")
    status: int | None = Field(default=None, ge=0, le=1)


class PasswordResetIn(BaseModel):
    new_password: str = Field(min_length=8, max_length=72)


class PasswordChangeIn(BaseModel):
    """本人改密：必须验旧密码，管理员重置走 PasswordResetIn。"""

    old_password: str = Field(min_length=6, max_length=72)
    new_password: str = Field(min_length=8, max_length=72)
