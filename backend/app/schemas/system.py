"""系统管理（角色/权限/字典/操作日志）出入参。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PermissionOut(BaseModel):
    id: int
    code: str
    module: str
    action: str
    name: str


class RoleOut(BaseModel):
    id: int
    code: str
    name: str
    is_builtin: int = Field(description="1 内置角色，不可删改")
    remark: str | None = None
    user_count: int = 0
    permission_codes: list[str] = Field(default_factory=list)


class RolePermissionIn(BaseModel):
    permission_ids: list[int] = Field(default_factory=list, description="完整快照，不是增量")


class RolePermissionOut(BaseModel):
    role_id: int
    permission_ids: list[int]
    permission_codes: list[str]


class DictOut(BaseModel):
    id: int
    dict_type: str
    dict_key: str
    dict_value: str
    sort: int
    remark: str | None = None


class DictIn(BaseModel):
    dict_type: str = Field(min_length=1, max_length=50)
    dict_key: str = Field(min_length=1, max_length=50)
    dict_value: str = Field(min_length=1, max_length=100)
    sort: int = 0
    remark: str | None = Field(default=None, max_length=200)


class DictUpdateIn(BaseModel):
    dict_value: str | None = Field(default=None, min_length=1, max_length=100)
    sort: int | None = None
    remark: str | None = Field(default=None, max_length=200)


class OpLogOut(BaseModel):
    id: int
    username: str | None = None
    module: str
    action: str
    target: str | None = None
    detail: dict | None = None
    ip: str | None = None
    create_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OpLogModuleOut(BaseModel):
    """日志页模块下拉的数据源：从库里实际出现过的 module 聚合。

    不写死枚举：写日志的地方散在各 Service，靠前端手抄一份模块清单必然漏
    （此前前端只列了 auth 与 system:*，知识库/工单/评估的日志根本筛不出来）。
    """

    module: str
    total: int = Field(description="该模块日志条数")
