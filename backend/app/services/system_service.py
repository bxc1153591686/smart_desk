"""系统管理业务：角色权限矩阵、数据字典、操作日志查询。

权限矩阵的两条规则放在 Service 而不是 DB：
- admin 内置角色不允许改（改坏了没人能进系统管理页）；
- 提交的是完整快照，多余的 id 直接忽略、缺失的视为取消勾选。
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.dict import SysDict
from app.repositories.dict_repo import DictRepository
from app.repositories.op_log_repo import OpLogRepository
from app.repositories.role_repo import RoleRepository
from app.schemas.system import (
    DictIn,
    DictOut,
    DictUpdateIn,
    OpLogModuleOut,
    OpLogOut,
    PermissionOut,
    RoleOut,
    RolePermissionOut,
)
from app.services import op_log_service

ADMIN_ROLE_CODE = "admin"


class SystemService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.roles = RoleRepository(db)
        self.dicts = DictRepository(db)
        self.logs = OpLogRepository(db)

    # ---------- 角色与权限 ----------
    async def list_roles(self) -> list[RoleOut]:
        # 角色数量固定（5 个内置），逐角色查计数比写一条带 GROUP BY 的复杂 SQL 更好读
        result: list[RoleOut] = []
        for role in await self.roles.list_all():
            result.append(
                RoleOut(
                    id=role.id,
                    code=role.code,
                    name=role.name,
                    is_builtin=role.is_builtin,
                    remark=role.remark,
                    user_count=await self.roles.user_count(role.id),
                    permission_codes=await self.roles.permission_codes(role.id),
                )
            )
        return result

    async def list_permissions(self) -> list[PermissionOut]:
        rows = await self.roles.list_permissions()
        return [
            PermissionOut(id=p.id, code=p.code, module=p.module, action=p.action, name=p.name)
            for p in rows
        ]

    async def get_role_permissions(self, role_id: int) -> RolePermissionOut:
        role = await self.roles.get_by_id(role_id)
        if role is None:
            raise BizException(ErrorCode.PARAM_INVALID, "角色不存在", 404)
        return RolePermissionOut(
            role_id=role_id,
            permission_ids=await self.roles.permission_ids(role_id),
            permission_codes=await self.roles.permission_codes(role_id),
        )

    async def set_role_permissions(
        self,
        role_id: int,
        permission_ids: list[int],
        operator: CurrentUser,
        ip: str | None,
    ) -> RolePermissionOut:
        role = await self.roles.get_by_id(role_id)
        if role is None:
            raise BizException(ErrorCode.PARAM_INVALID, "角色不存在", 404)
        if role.code == ADMIN_ROLE_CODE:
            # 只锁 admin：其余内置角色的矩阵本来就是给管理员勾的，
            # is_builtin 约束的是"角色本身不可删除"，不是"权限不可改"
            raise BizException(ErrorCode.FORBIDDEN, "管理员角色的权限不可修改", 403)

        valid_ids = {p.id for p in await self.roles.list_permissions()}
        unknown = set(permission_ids) - valid_ids
        if unknown:
            raise BizException(ErrorCode.PARAM_INVALID, f"存在无效权限 id：{sorted(unknown)}")

        await self.roles.replace_permissions(role_id, sorted(set(permission_ids)))
        await op_log_service.record(
            self.db,
            operator,
            module="system:role",
            action="update-permissions",
            target=f"role:{role_id}",
            detail={"role": role.code, "permission_ids": sorted(set(permission_ids))},
            ip=ip,
        )
        await self.db.commit()
        return RolePermissionOut(
            role_id=role_id,
            permission_ids=await self.roles.permission_ids(role_id),
            permission_codes=await self.roles.permission_codes(role_id),
        )

    # ---------- 数据字典 ----------
    async def list_dicts(self, dict_type: str | None) -> list[DictOut]:
        rows = await self.dicts.list_by_type(dict_type)
        return [
            DictOut(
                id=d.id,
                dict_type=d.dict_type,
                dict_key=d.dict_key,
                dict_value=d.dict_value,
                sort=d.sort,
                remark=d.remark,
            )
            for d in rows
        ]

    async def create_dict(self, data: DictIn, operator: CurrentUser, ip: str | None) -> DictOut:
        if await self.dicts.exists(data.dict_type, data.dict_key):
            raise BizException(ErrorCode.PARAM_INVALID, "同类型下的字典键已存在")
        item = SysDict(
            dict_type=data.dict_type,
            dict_key=data.dict_key,
            dict_value=data.dict_value,
            sort=data.sort,
            remark=data.remark,
        )
        self.dicts.add(item)
        await op_log_service.record(
            self.db,
            operator,
            module="system:dict",
            action="create",
            target=f"dict:{data.dict_type}.{data.dict_key}",
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(item)
        return DictOut(
            id=item.id,
            dict_type=item.dict_type,
            dict_key=item.dict_key,
            dict_value=item.dict_value,
            sort=item.sort,
            remark=item.remark,
        )

    async def update_dict(
        self, item_id: int, data: DictUpdateIn, operator: CurrentUser, ip: str | None
    ) -> DictOut:
        item = await self.dicts.get_by_id(item_id)
        if item is None:
            raise BizException(ErrorCode.PARAM_INVALID, "字典项不存在", 404)
        for field in ("dict_value", "sort", "remark"):
            value = getattr(data, field)
            if value is not None:
                setattr(item, field, value)
        await op_log_service.record(
            self.db,
            operator,
            module="system:dict",
            action="update",
            target=f"dict:{item.dict_type}.{item.dict_key}",
            ip=ip,
        )
        await self.db.commit()
        return DictOut(
            id=item.id,
            dict_type=item.dict_type,
            dict_key=item.dict_key,
            dict_value=item.dict_value,
            sort=item.sort,
            remark=item.remark,
        )

    async def delete_dict(self, item_id: int, operator: CurrentUser, ip: str | None) -> None:
        item = await self.dicts.get_by_id(item_id)
        if item is None:
            raise BizException(ErrorCode.PARAM_INVALID, "字典项不存在", 404)
        # 软删：工单里存的是 dict_key，历史数据仍要能解析出展示值
        item.is_deleted = 1
        await op_log_service.record(
            self.db,
            operator,
            module="system:dict",
            action="delete",
            target=f"dict:{item.dict_type}.{item.dict_key}",
            ip=ip,
        )
        await self.db.commit()

    # ---------- 操作日志 ----------
    async def list_logs(
        self, *, offset: int, limit: int, module: str | None, username: str | None
    ) -> tuple[list[OpLogOut], int]:
        rows, total = await self.logs.list_page(
            offset=offset, limit=limit, module=module, username=username
        )
        return [OpLogOut.model_validate(r) for r in rows], total

    async def list_log_modules(self) -> list[OpLogModuleOut]:
        rows = await self.logs.count_by_module()
        return [OpLogModuleOut(module=module, total=total) for module, total in rows]
