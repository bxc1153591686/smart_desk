"""知识库服务：上传 → 解析 → 分块 → 入库 → 检索 → 删除同步。

## 事务与索引的一致性（最容易出错的地方）

SQL 和 Chroma 没有共同事务，只能定一个偏序并保证"失败可收敛"：

**写入**：插分块行 → flush 拿到自增 id（vector_id 用 `ch{id}`，天然幂等）→ upsert 向量
→ 回填 vector_id → commit。若中途失败，先在 Chroma 里按 document_id 清一遍再抛错——
宁可多清一次，也不能留"检索得到、库里查不到"的孤儿向量。

**删除**：先删向量，再删分块行，最后软删文档。顺序反了最坏留下孤儿（上面那条），
按这个顺序最坏是"行还在、向量没了"，重跑一次删除就能收敛（R-08 要求失效内容
不再进入检索——只要向量先没了，检索就不可能命中）。

## 为什么同步做完（不做后台任务）

演示库文档量在几十篇、单篇几千字，一次上传的向量化在 1~3 秒内完成，
同步返回能让用户立刻看到分块预览，也让失败原因直接呈现在上传结果里。
真要异步就得引入任务队列 + 轮询接口，阶段一没有这个必要。
"""

from __future__ import annotations

import logging
import time
import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.rag import RagChunk, RagDocument
from app.rag import loader
from app.rag.chunker import chunk_text
from app.rag.embedder import get_embedder
from app.rag.vector_store import get_vector_store
from app.repositories.kb_repo import KbRepository
from app.repositories.user_repo import UserRepository
from app.schemas.kb import (
    KbChunkOut,
    KbDocumentOut,
    KbReindexIn,
    KbSearchHit,
    KbSearchOut,
    KbStatsOut,
)
from app.services import op_log_service
from app.utils.desensitize import mask_name

logger = logging.getLogger(__name__)


class KbService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = KbRepository(db)
        self.users = UserRepository(db)
        self.vectors = get_vector_store()
        self.embedder = get_embedder()

    # ------------------------------------------------------------------ 出参
    async def _to_out(self, doc: RagDocument, owner_name: str | None) -> KbDocumentOut:
        return KbDocumentOut(
            id=doc.id,
            doc_name=doc.doc_name,
            file_type=doc.file_type,
            file_size=doc.file_size,
            chunk_count=doc.chunk_count,
            chunk_size=doc.chunk_size,
            chunk_overlap=doc.chunk_overlap,
            status=doc.status,
            remark=doc.remark,
            owner_name=mask_name(owner_name),
            create_at=doc.create_at,
        )

    async def list_documents(
        self, *, offset: int, limit: int, status: str | None, keyword: str | None
    ) -> tuple[list[KbDocumentOut], int]:
        rows, total = await self.repo.list_documents(
            offset=offset, limit=limit, status=status, keyword=keyword
        )
        names = await self.users.names_by_ids([r.owner_id for r in rows if r.owner_id])
        return [await self._to_out(r, names.get(r.owner_id or 0)) for r in rows], total

    async def get_document(self, document_id: int) -> KbDocumentOut:
        doc = await self._require(document_id)
        names = await self.users.names_by_ids([doc.owner_id] if doc.owner_id else [])
        return await self._to_out(doc, names.get(doc.owner_id or 0))

    async def list_chunks(
        self, document_id: int, *, offset: int, limit: int
    ) -> tuple[KbDocumentOut, list[KbChunkOut], int]:
        doc = await self._require(document_id)
        rows, total = await self.repo.list_chunks(document_id, offset=offset, limit=limit)
        names = await self.users.names_by_ids([doc.owner_id] if doc.owner_id else [])
        items = [
            KbChunkOut(
                id=c.id,
                chunk_index=c.chunk_index,
                content=c.content,
                page_no=c.page_no,
                char_start=c.char_start,
                char_end=c.char_end,
                token_count=c.token_count,
            )
            for c in rows
        ]
        return await self._to_out(doc, names.get(doc.owner_id or 0)), items, total

    # ------------------------------------------------------------------ 上传
    async def upload(
        self,
        *,
        filename: str,
        raw: bytes,
        remark: str | None,
        user: CurrentUser,
        ip: str | None,
    ) -> KbDocumentOut:
        limit = settings.kb_max_file_mb * 1024 * 1024
        if len(raw) > limit:
            raise BizException(
                ErrorCode.PARAM_INVALID, f"文件超过 {settings.kb_max_file_mb}MB 上限"
            )
        ext = Path(filename).suffix.lower()
        # 先解析再落盘：格式不支持/扫描件无文本这类错误，不该在磁盘上留下孤儿文件
        pages = loader.load_bytes(filename, raw)

        target_dir = settings.kb_path
        target_dir.mkdir(parents=True, exist_ok=True)
        stored = f"{uuid.uuid4().hex[:12]}{ext}"
        (target_dir / stored).write_bytes(raw)

        doc = RagDocument(
            doc_name=filename,
            file_type=ext.lstrip("."),
            file_path=f"{settings.kb_upload_dir.rstrip('/')}/{stored}",
            file_size=len(raw),
            chunk_count=0,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            status="pending",
            owner_id=user.id,
            remark=remark,
        )
        self.repo.add_document(doc)
        await self.db.flush()

        try:
            count = await self._ingest(
                doc, pages, size=settings.chunk_size, overlap=settings.chunk_overlap
            )
        except Exception:
            # 入库失败：标记 failed 并把已写入的向量清掉，让文档状态如实反映"不可检索"
            await self.db.rollback()
            doc = await self._require(doc.id)
            doc.status = "failed"
            await self.db.commit()
            await self._safe_purge_vectors(doc.id)
            raise

        doc.status = "ready"
        doc.chunk_count = count
        await op_log_service.record(
            self.db,
            user,
            module="kb",
            action="upload",
            target=f"doc:{doc.id}",
            detail={"name": filename, "chunks": count, "size": len(raw)},
            ip=ip,
        )
        await self.db.commit()
        # create_at 是服务端默认值，INSERT 后未加载；异步会话惰性加载会抛 MissingGreenlet
        await self.db.refresh(doc)
        names = await self.users.names_by_ids([user.id])
        return await self._to_out(doc, names.get(user.id))

    async def _ingest(
        self, doc: RagDocument, pages: list[loader.Page], *, size: int, overlap: int
    ) -> int:
        """分块 → 插行 → 向量化 → 回填 vector_id。返回分块数。"""
        chunks: list[RagChunk] = []
        for page in pages:
            for c in chunk_text(page.text, size=size, overlap=overlap):
                chunks.append(
                    RagChunk(
                        document_id=doc.id,
                        chunk_index=len(chunks),
                        content=c.content,
                        page_no=page.page_no,
                        char_start=c.char_start,
                        char_end=c.char_end,
                        token_count=c.token_count,
                    )
                )
        if not chunks:
            raise BizException(ErrorCode.KB_PARSE_FAILED, "解析后没有可入库的文本")

        self.repo.add_chunks(chunks)
        await self.db.flush()  # 拿到自增 id，vector_id 才有值可写

        vectors = await self.embedder.embed([c.content for c in chunks])
        await self.vectors.upsert(
            ids=[f"ch{c.id}" for c in chunks],
            vectors=vectors,
            documents=[c.content for c in chunks],
            metadatas=[
                {
                    "document_id": c.document_id,
                    "chunk_index": c.chunk_index,
                    # page_no 为 None 的键必须剔掉：Chroma 的 metadata 不接受 null
                    **({"page_no": c.page_no} if c.page_no is not None else {}),
                    "doc_name": doc.doc_name,
                }
                for c in chunks
            ],
        )
        for c in chunks:
            c.vector_id = f"ch{c.id}"
        return len(chunks)

    async def _safe_purge_vectors(self, document_id: int) -> None:
        try:
            await self.vectors.delete_by_document(document_id)
        except Exception:  # 清理失败只记日志：主要错误已在上层抛出，别把它盖掉
            logger.exception("清理向量失败 document_id=%s", document_id)

    # ------------------------------------------------------------------ 重建索引
    async def reindex(
        self, document_id: int, data: KbReindexIn, user: CurrentUser, ip: str | None
    ) -> KbDocumentOut:
        doc = await self._require(document_id)
        path = self._file_path(doc)
        if not path.exists():
            raise BizException(ErrorCode.KB_NOT_READY, "原始文件已不存在（可能被清理），请重新上传")
        size = data.chunk_size or settings.chunk_size
        overlap = settings.chunk_overlap if data.chunk_overlap is None else data.chunk_overlap
        pages = loader.load_bytes(doc.doc_name, path.read_bytes())

        # 重建即"换一套分块"：旧向量与旧行先清掉，否则新旧片段同时命中会重复
        await self.vectors.delete_by_document(doc.id)
        await self.repo.delete_chunks(doc.id)
        await self.db.flush()
        try:
            count = await self._ingest(doc, pages, size=size, overlap=overlap)
        except Exception:
            await self.db.rollback()
            doc = await self._require(document_id)
            doc.status = "failed"
            doc.chunk_count = 0
            await self.db.commit()
            await self._safe_purge_vectors(document_id)
            raise

        doc.status = "ready"
        doc.chunk_count = count
        doc.chunk_size = size
        doc.chunk_overlap = overlap
        await op_log_service.record(
            self.db,
            user,
            module="kb",
            action="reindex",
            target=f"doc:{doc.id}",
            detail={"chunks": count, "chunk_size": size, "chunk_overlap": overlap},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(doc)
        names = await self.users.names_by_ids([doc.owner_id] if doc.owner_id else [])
        return await self._to_out(doc, names.get(doc.owner_id or 0))

    # ------------------------------------------------------------------ 删除
    async def delete(self, document_id: int, user: CurrentUser, ip: str | None) -> None:
        doc = await self._require(document_id)
        await self.vectors.delete_by_document(doc.id)
        await self.repo.delete_chunks(doc.id)
        doc.is_deleted = 1
        doc.status = "deleted"
        await op_log_service.record(
            self.db,
            user,
            module="kb",
            action="delete",
            target=f"doc:{doc.id}",
            detail={"name": doc.doc_name, "chunks": doc.chunk_count},
            ip=ip,
        )
        await self.db.commit()
        # 原始文件保留：软删除要可追溯，误删后还能拿文件重建；空间由运维脚本清理

    # ------------------------------------------------------------------ 检索
    async def search(self, query: str, top_k: int, document_ids: list[int] | None) -> KbSearchOut:
        started = time.perf_counter()
        vec = (await self.embedder.embed([query]))[0]
        where = {"document_id": {"$in": document_ids}} if document_ids else None
        hits = await self.vectors.query(vec, top_k=top_k, where=where)

        # Chroma 只当索引：正文与文档名一律回 MySQL 取，避免两处文本不一致
        rows = await self.repo.chunks_by_vector_ids([h.vector_id for h in hits])
        by_vector = {r.vector_id: r for r in rows}
        doc_ids = {r.document_id for r in rows}
        docs: dict[int, RagDocument] = {}
        for did in doc_ids:
            d = await self.repo.get_document(did)
            if d is not None:  # 软删除的文档即使还有残留向量也不返回（R-08）
                docs[did] = d

        items: list[KbSearchHit] = []
        for h in hits:
            row = by_vector.get(h.vector_id)
            if row is None:
                continue
            doc = docs.get(row.document_id)
            if doc is None:
                continue
            items.append(
                KbSearchHit(
                    chunk_id=row.id,
                    document_id=doc.id,
                    doc_name=doc.doc_name,
                    chunk_index=row.chunk_index,
                    page_no=row.page_no,
                    score=h.score,
                    content=row.content,
                    citation=self._citation(doc, row),
                )
            )
        took = int((time.perf_counter() - started) * 1000)
        note = None
        if not items:
            # 检索无结果 ≠ 模型失败：前者是正常业务结果（资料未覆盖），必须分开反馈（R-07）
            note = "知识库中没有匹配内容；这属于资料未覆盖，不代表检索服务异常"
        return KbSearchOut(
            query=query,
            top_k=top_k,
            hits=items,
            took_ms=took,
            embedding=self.embedder.name,
            note=note,
        )

    # ------------------------------------------------------------------ 统计
    async def stats(self) -> KbStatsOut:
        health = await self.vectors.health()
        docs = await self.repo.list_documents(offset=0, limit=1, status=None, keyword=None)
        return KbStatsOut(
            documents=docs[1],
            ready=await self.repo.count_by_status("ready"),
            failed=await self.repo.count_by_status("failed"),
            chunks=await self.repo.count_chunks(),
            vectors=health["vectors"],
            collection=health["collection"],
            embedding=self.embedder.name,
        )

    # ------------------------------------------------------------------ 内部
    async def _require(self, document_id: int) -> RagDocument:
        doc = await self.repo.get_document(document_id)
        if doc is None:
            raise BizException(ErrorCode.DOC_NOT_FOUND, "文档不存在或已删除", 404)
        return doc

    @staticmethod
    def _file_path(doc: RagDocument) -> Path:
        if not doc.file_path:
            raise BizException(ErrorCode.KB_NOT_READY, "该文档没有原始文件，无法重建索引")
        p = Path(doc.file_path)
        return p if p.is_absolute() else (Path(__file__).resolve().parents[3] / p)

    @staticmethod
    def _citation(doc: RagDocument, chunk: RagChunk) -> str:
        """引用要能被人对着原文核对：文档名 + 页码 + 片段序号（R-06）。"""
        page = f" 第{chunk.page_no}页" if chunk.page_no else ""
        return f"{doc.doc_name}{page} #{chunk.chunk_index}"
