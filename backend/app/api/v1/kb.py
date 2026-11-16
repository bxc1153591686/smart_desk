"""知识库接口：文档管理（上传/预览/重建/删除）+ 独立检索。

权限两条（对应种子矩阵）：
- kb:manage → 文档管理（主管/二线/admin）
- kb:chat   → 检索与问答（一线也有；他们才是最常查资料的人）

检索单独开放成接口，是为了把「检索质量」和「回答质量」解耦：评估页与联调
都直接看片段/来源/分数，不必先跑一遍大模型，问题定位快得多。
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.response import ApiResponse, PageResult
from app.rag import rewrite
from app.schemas.kb import (
    KbChunksOut,
    KbDocumentOut,
    KbNameCheckItem,
    KbReindexIn,
    KbSearchOut,
    KbStatsOut,
)
from app.services.kb_service import KbService
from app.utils.pagination import PageDep
from app.utils.request import client_ip

router = APIRouter(prefix="/kb", tags=["知识库"])

CanManage = Annotated[CurrentUser, Depends(require_permission("kb:manage"))]
CanChat = Annotated[CurrentUser, Depends(require_permission("kb:chat"))]


@router.get("/documents", summary="文档分页列表")
async def list_documents(
    db: DbSession,
    _: CanManage,
    page: PageDep,
    status: Annotated[str | None, Query(description="pending/ready/failed")] = None,
    keyword: Annotated[str | None, Query(description="文档名模糊")] = None,
) -> ApiResponse[PageResult[KbDocumentOut]]:
    items, total = await KbService(db).list_documents(
        offset=page.offset, limit=page.limit, status=status, keyword=keyword
    )
    return ApiResponse.ok(page.wrap(items, total))


@router.post("/documents/check-names", summary="上传前批量查重（只查不写）")
async def check_names(
    names: list[str], db: DbSession, _: CanManage
) -> ApiResponse[list[KbNameCheckItem]]:
    if len(names) > 200:
        return ApiResponse.ok([])
    found = await KbService(db).repo.find_by_names(names)
    return ApiResponse.ok(
        [
            KbNameCheckItem(
                doc_name=name,
                exists=name in found,
                document_id=found[name].id if name in found else None,
                status=found[name].status if name in found else None,
            )
            for name in names
        ]
    )


@router.post("/documents", summary="上传文档（同步分块入库）")
async def upload_document(
    db: DbSession,
    user: CanManage,
    request: Request,
    file: Annotated[UploadFile, File(description="md / txt / pdf，≤20MB")],
    remark: Annotated[str | None, Form(description="版本或适用范围说明")] = None,
) -> ApiResponse[KbDocumentOut]:
    raw = await file.read()
    doc = await KbService(db).upload(
        filename=file.filename or "unnamed",
        raw=raw,
        remark=remark,
        user=user,
        ip=client_ip(request),
    )
    return ApiResponse.ok(doc, msg=f"已入库，共 {doc.chunk_count} 个片段")


@router.get("/documents/{document_id}", summary="文档详情")
async def get_document(db: DbSession, _: CanManage, document_id: int) -> ApiResponse[KbDocumentOut]:
    return ApiResponse.ok(await KbService(db).get_document(document_id))


@router.get("/documents/{document_id}/chunks", summary="分块预览")
async def list_chunks(
    db: DbSession, _: CanManage, document_id: int, page: PageDep
) -> ApiResponse[KbChunksOut]:
    doc, items, total = await KbService(db).list_chunks(
        document_id, offset=page.offset, limit=page.limit
    )
    return ApiResponse.ok(
        KbChunksOut(
            document=doc,
            # 用文档入库时实际生效的参数，不是当前全局默认值——重建过索引就不同了
            chunk_size=doc.chunk_size or settings.chunk_size,
            chunk_overlap=doc.chunk_overlap or 0,
            items=items,
            total=total,
            page=page.page,
            page_size=page.page_size,
        )
    )


@router.post("/documents/{document_id}/reindex", summary="重建索引（可换分块参数）")
async def reindex_document(
    db: DbSession,
    user: CanManage,
    request: Request,
    document_id: int,
    data: KbReindexIn,
) -> ApiResponse[KbDocumentOut]:
    doc = await KbService(db).reindex(document_id, data, user=user, ip=client_ip(request))
    return ApiResponse.ok(doc, msg=f"已重建，共 {doc.chunk_count} 个片段")


@router.delete("/documents/{document_id}", summary="删除文档并同步删除向量")
async def delete_document(
    db: DbSession, user: CanManage, request: Request, document_id: int
) -> ApiResponse[None]:
    await KbService(db).delete(document_id, user=user, ip=client_ip(request))
    return ApiResponse.ok(None, msg="已删除，相关片段不再参与检索")


@router.get("/search", summary="独立检索（返回片段/来源/分数）")
async def search(
    db: DbSession,
    _: CanChat,
    q: Annotated[str, Query(min_length=1, max_length=500, description="检索问题")],
    top_k: Annotated[int, Query(ge=1, le=20)] = 5,
    document_ids: Annotated[list[int] | None, Query(description="限定文档范围，可重复传")] = None,
    mode: Annotated[
        Literal["vector", "hybrid", "hybrid_rerank"] | None,
        Query(description="检索方式；不传用配置默认值"),
    ] = None,
    expand: Annotated[bool, Query(description="是否先做同义扩写再检索")] = False,
) -> ApiResponse[KbSearchOut]:
    extra: list[str] = []
    if expand:
        # 扩写失败不阻断检索：返回空列表即只用原问句，note 落到结果里说明
        extra, _note = await rewrite.expand_queries(q)
    return ApiResponse.ok(
        await KbService(db).search(q, top_k, document_ids, mode=mode, extra_queries=extra)
    )


@router.get("/stats", summary="知识库统计（文档/片段/向量数）")
async def stats(db: DbSession, _: CanManage) -> ApiResponse[KbStatsOut]:
    return ApiResponse.ok(await KbService(db).stats())
