"""Chroma 向量库读写。

分工（rag_spec + 模型注释已定）：MySQL 是事实源，Chroma 只是索引。
- 写入：MySQL 先落 rag_chunk（拿到自增 id 生成 vector_id），再 upsert 向量；
- 删除：先删向量再删 MySQL 行——顺序反了会出现"行没了但向量还在"的孤儿片段，
  检索命中后在 MySQL 查不到内容，比多删一段更难受。
  反过来，先删向量后删行最坏结果是"行还在但向量没了"，重跑一次删除即可收敛。

Chroma 的客户端是同步的（进程内 sqlite + hnsw），直接 await 会阻塞事件循环，
所以全部调用套 asyncio.to_thread。
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import settings
from app.core.exceptions import BizException, ErrorCode

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class VectorHit:
    vector_id: str
    content: str
    metadata: dict = field(default_factory=dict)
    score: float = 0.0  # 余弦相似度，越大越相近


class VectorStore:
    def __init__(self, path: Path, collection: str, dim: int) -> None:
        self._path = path
        self._name = collection
        self._dim = dim
        self._client = None
        self._collection = None
        self._lock = threading.Lock()

    # ---- 内部：懒初始化 ----
    def _ensure(self):
        if self._collection is not None:
            return self._collection
        with self._lock:
            if self._collection is not None:
                return self._collection
            try:
                import chromadb  # noqa: PLC0415
            except ImportError as exc:  # pragma: no cover
                raise BizException(ErrorCode.KB_EMBEDDING_FAILED, "未安装 chromadb", 500) from exc
            self._path.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self._path))
            col = self._client.get_or_create_collection(
                name=self._name,
                metadata={"hnsw:space": "cosine", "dim": self._dim},
            )
            stored = (col.metadata or {}).get("dim")
            if stored is not None and int(stored) != self._dim:
                # 换过 embedding 模型却没重建 collection：不拦下来的话，新向量写不进去或
                # 相似度全乱，而且错误发生在检索阶段，很难定位。
                raise BizException(
                    ErrorCode.KB_EMBEDDING_FAILED,
                    f"向量维度不一致：collection 为 {stored}，当前模型为 {self._dim}；"
                    "请更换 CHROMA_COLLECTION 或清空后重建索引",
                    500,
                )
            self._collection = col
            return col

    # ---- 写 ----
    async def upsert(
        self,
        *,
        ids: list[str],
        vectors: list[list[float]],
        documents: list[str],
        metadatas: list[dict],
    ) -> None:
        if not ids:
            return
        col = self._ensure()
        await asyncio.to_thread(
            col.upsert,
            ids=ids,
            embeddings=vectors,
            documents=documents,
            metadatas=metadatas,
        )

    async def delete(self, ids: list[str]) -> None:
        if not ids:
            return
        col = self._ensure()
        await asyncio.to_thread(col.delete, ids=ids)

    async def delete_by_document(self, document_id: int) -> None:
        col = self._ensure()
        await asyncio.to_thread(col.delete, where={"document_id": document_id})

    # ---- 读 ----
    async def query(
        self, vector: list[float], top_k: int, where: dict | None = None
    ) -> list[VectorHit]:
        col = self._ensure()
        res = await asyncio.to_thread(
            col.query,
            query_embeddings=[vector],
            n_results=max(1, top_k),
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        hits: list[VectorHit] = []
        for i, vid in enumerate(ids):
            # cosine 距离 ∈ [0,2] → 相似度 = 1 - distance，负数说明完全反向
            score = 1.0 - float(dists[i]) if i < len(dists) else 0.0
            hits.append(
                VectorHit(
                    vector_id=vid,
                    content=docs[i] if i < len(docs) else "",
                    metadata=dict(metas[i] or {}) if i < len(metas) else {},
                    score=round(score, 4),
                )
            )
        return hits

    async def count(self) -> int:
        col = self._ensure()
        return int(await asyncio.to_thread(col.count))

    async def health(self) -> dict:
        col = self._ensure()
        return {
            "collection": self._name,
            "path": str(self._path),
            "dim": self._dim,
            "vectors": int(await asyncio.to_thread(col.count)),
        }


_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    global _store  # noqa: PLW0603 - 进程级单例
    if _store is None:
        from app.rag.embedder import get_embedder  # 延迟 import，避免循环依赖

        _store = VectorStore(settings.chroma_path, settings.chroma_collection, get_embedder().dim)
    return _store


def reset_vector_store() -> None:
    global _store  # noqa: PLW0603
    _store = None
