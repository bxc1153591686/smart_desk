"""模型服务接口：清单 + CRUD + 默认模型 + 连通性测试。

一个权限码（`model:manage`）。测试接口也挂它：能改配置的人才能探测"这把 key 通不通"，
否则等于给任何登录用户开了一个"用服务器 IP 打任意 base_url"的口子（SSRF 面）。
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.response import ApiResponse
from app.schemas.agent import ModelIn, ModelOut, ModelTestOut
from app.services.model_service import ModelService
from app.utils.request import client_ip

router = APIRouter(prefix="/models", tags=["模型服务"])

CanManage = Annotated[CurrentUser, Depends(require_permission("model:manage"))]


@router.get("", summary="模型清单（默认模型置顶）")
async def list_models(
    db: DbSession,
    _: CanManage,
    keyword: Annotated[str | None, Query(max_length=64)] = None,
    provider: Annotated[str | None, Query(max_length=20)] = None,
) -> ApiResponse[list[ModelOut]]:
    return ApiResponse.ok(await ModelService(db).list_models(keyword=keyword, provider=provider))


@router.post("", summary="新增模型服务")
async def create_model(
    db: DbSession, user: CanManage, request: Request, data: ModelIn
) -> ApiResponse[ModelOut]:
    return ApiResponse.ok(await ModelService(db).create(data, user, client_ip(request)))


@router.put("/{model_id}", summary="编辑模型服务")
async def update_model(
    db: DbSession,
    user: CanManage,
    request: Request,
    data: ModelIn,
    model_id: Annotated[int, Path(ge=1)],
) -> ApiResponse[ModelOut]:
    return ApiResponse.ok(await ModelService(db).update(model_id, data, user, client_ip(request)))


@router.delete("/{model_id}", summary="删除模型服务（默认模型与在用模型不可删）")
async def delete_model(
    db: DbSession, user: CanManage, request: Request, model_id: Annotated[int, Path(ge=1)]
) -> ApiResponse[None]:
    await ModelService(db).delete(model_id, user, client_ip(request))
    return ApiResponse.ok(None)


@router.post("/{model_id}/default", summary="设为默认模型")
async def set_default(
    db: DbSession, user: CanManage, request: Request, model_id: Annotated[int, Path(ge=1)]
) -> ApiResponse[ModelOut]:
    return ApiResponse.ok(await ModelService(db).set_default(model_id, user, client_ip(request)))


@router.post("/{model_id}/test", summary="连通性测试（按真实调用路径打一次最小请求）")
async def test_model(
    db: DbSession, _: CanManage, model_id: Annotated[int, Path(ge=1)]
) -> ApiResponse[ModelTestOut]:
    return ApiResponse.ok(await ModelService(db).test(model_id))
