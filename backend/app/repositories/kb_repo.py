"""知识库仓储（只构造语句，不 commit）。"""

from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rag import RagChunk, RagDocument


class KbRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------ 文档
    def add_document(self, doc: RagDocument) -> RagDocument:
        self.db.add(doc)
        return doc

    async def get_document(self, document_id: int) -> RagDocument | None:
        return (
            await self.db.scalars(
                select(RagDocument).where(
                    RagDocument.id == document_id, RagDocument.is_deleted == 0
                )
            )
        ).first()

    async def find_by_names(self, names: list[str]) -> dict[str, RagDocument]:
        """按文件名查已存在文档（上传去重/提示用），一次 IN 查询。"""
        if not names:
            return {}
        rows = (
            await self.db.scalars(
                select(RagDocument).where(
                    RagDocument.is_deleted == 0, RagDocument.doc_name.in_(names)
                )
            )
        ).all()
        return {r.doc_name: r for r in rows}

    async def list_documents(
        self, *, offset: int, limit: int, status: str | None, keyword: str | None
    ) -> tuple[list[RagDocument], int]:
        conds: list[Any] = [RagDocument.is_deleted == 0]
        if status:
            conds.append(RagDocument.status == status)
        if keyword:
            conds.append(RagDocument.doc_name.like(f"%{keyword}%"))
        rows = (
            await self.db.scalars(
                select(RagDocument)
                .where(*conds)
                .order_by(RagDocument.create_at.desc(), RagDocument.id.desc())
                .offset(offset)
                .limit(limit)
            )
        ).all()
        total = (
            await self.db.execute(select(func.count()).select_from(RagDocument).where(*conds))
        ).scalar_one()
        return list(rows), total

    async def count_by_status(self, status: str) -> int:
        return (
            await self.db.execute(
                select(func.count())
                .select_from(RagDocument)
                .where(RagDocument.status == status, RagDocument.is_deleted == 0)
            )
        ).scalar_one()

    # ------------------------------------------------------------------ 分块
    def add_chunks(self, chunks: list[RagChunk]) -> None:
        self.db.add_all(chunks)

    async def list_chunks(
        self, document_id: int, *, offset: int, limit: int
    ) -> tuple[list[RagChunk], int]:
        rows = (
            await self.db.scalars(
                select(RagChunk)
                .where(RagChunk.document_id == document_id)
                .order_by(RagChunk.chunk_index)
                .offset(offset)
                .limit(limit)
            )
        ).all()
        total = (
            await self.db.execute(
                select(func.count())
                .select_from(RagChunk)
                .where(RagChunk.document_id == document_id)
            )
        ).scalar_one()
        return list(rows), total

    async def documents_by_ids(self, document_ids: list[int]) -> list[RagDocument]:
        """检索命中后一次性回表取文档：只取未软删的，口径与 get_document 一致。"""
        ids = list({did for did in document_ids if did})
        if not ids:
            return []
        rows = await self.db.scalars(
            select(RagDocument).where(
                RagDocument.id.in_(ids), RagDocument.is_deleted == 0
            )
        )
        return list(rows.all())

    async def chunks_by_vector_ids(self, vector_ids: list[str]) -> list[RagChunk]:
        if not vector_ids:
            return []
        rows = await self.db.scalars(select(RagChunk).where(RagChunk.vector_id.in_(vector_ids)))
        return list(rows.all())

    async def chunks_by_ids(self, chunk_ids: list[int]) -> list[RagChunk]:
        """BM25 召回的是 chunk_id（它不经过向量库），这里按主键回表。"""
        if not chunk_ids:
            return []
        rows = await self.db.scalars(select(RagChunk).where(RagChunk.id.in_(chunk_ids)))
        return list(rows.all())

    async def chunk_fingerprint(self) -> tuple[int, int]:
        """(片段数, 最大 id)：BM25 索引靠它判断要不要重建。

        用 count + max(id) 而不是 update_at：写入只增不改，删除会让 count 变小，
        两者的组合足以覆盖"上传/删除/重建索引"三种变更，且比扫全表便宜。
        """
        row = (
            await self.db.execute(select(func.count(), func.max(RagChunk.id)).select_from(RagChunk))
        ).one()
        return int(row[0] or 0), int(row[1] or 0)

    async def all_chunks_for_index(self) -> list[tuple[int, str]]:
        """BM25 建索引用：只取 id 与正文，不实例化 ORM 对象（几千行时差别明显）。"""
        rows = await self.db.execute(select(RagChunk.id, RagChunk.content))
        return [(int(cid), content or "") for cid, content in rows.all()]

    async def all_chunks_with_doc(self) -> list[tuple[int, int, str]]:
        """图检索建图用：(chunk_id, document_id, content)。

        与 BM25 的 all_chunks_for_index 分开：图需要 document_id 来连 NEXT 边，
        但同样只取三列、不实例化 ORM。
        """
        rows = await self.db.execute(
            select(RagChunk.id, RagChunk.document_id, RagChunk.content)
        )
        return [(int(cid), int(doc), content or "") for cid, doc, content in rows.all()]

    async def count_chunks(self) -> int:
        return (await self.db.execute(select(func.count()).select_from(RagChunk))).scalar_one()

    async def count_chunks_by_document(self, document_id: int) -> int:
        return (
            await self.db.execute(
                select(func.count())
                .select_from(RagChunk)
                .where(RagChunk.document_id == document_id)
            )
        ).scalar_one()

    async def delete_chunks(self, document_id: int) -> None:
        # 分块表没有软删除：内容已在 Chroma 里删掉，留着行只会让「库里有多少片段」
        # 和「能检索到多少片段」对不上。审计走 sys_op_log，不靠这张表。
        await self.db.execute(delete(RagChunk).where(RagChunk.document_id == document_id))


def alive_documents() -> Select:
    return select(RagDocument).where(RagDocument.is_deleted == 0)
