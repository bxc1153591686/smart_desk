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
                .order_by(RagDocument.create_at.desc())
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

    async def chunks_by_vector_ids(self, vector_ids: list[str]) -> list[RagChunk]:
        if not vector_ids:
            return []
        rows = await self.db.scalars(select(RagChunk).where(RagChunk.vector_id.in_(vector_ids)))
        return list(rows.all())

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
