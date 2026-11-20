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
from app.rag import bm25, graph, loader, modules, reranker, retriever
from app.rag.chunker import chunk_text
from app.rag.embedder import get_embedder
from app.rag.graph import GraphHit
from app.rag.retriever import Candidate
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


def _chunk_id_of(vector_id: str) -> int | None:
    """vector_id 的格式是 `ch{chunk_id}`（见 _ingest）。

    解析失败返回 None 而不是抛错：向量库里混进一条格式不对的 id 时，
    应该跳过它继续检索，而不是让整个知识库搜不出东西。
    """
    if not vector_id.startswith("ch"):
        return None
    try:
        return int(vector_id[2:])
    except ValueError:
        return None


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
        # 重复上传保护：同名文档已存在就拒绝，不产生第二份知识库文档与重复向量。
        # 放在解析与落盘之前，失败时磁盘和数据库都不留痕。
        dup = (await self.repo.find_by_names([filename])).get(filename)
        if dup:
            raise BizException(
                ErrorCode.PARAM_INVALID,
                f"知识库已存在同名文档「{filename}」（#{dup.id}，状态 {dup.status}）。"
                "如要更新内容，请先删除旧文档或改名后重新上传，避免重复入库。",
            )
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
        # 文档行先单独落库：下面 _ingest 失败时需要 rollback 事务，再把这条 doc
        # 标记为 failed。若这里只 flush，rollback 会把 INSERT 一起撤销，
        # _require(doc.id) 必然 404，状态改不了、向量也清不掉。
        await self.db.commit()
        await self.db.refresh(doc)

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
        # 关键词索引跟着片段走：写成功就失效，下次检索按新 fingerprint 重建
        bm25.invalidate()
        graph.invalidate()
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
            # rollback 只是把开头删掉的旧分块行"复活"；向量已经删了，
            # 必须把这些行真正删掉并提交，否则 MySQL 有分块、Chroma 没向量，
            # chunk_count=0 与统计口径自相矛盾。
            await self.db.rollback()
            await self.repo.delete_chunks(document_id)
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
        bm25.invalidate()
        graph.invalidate()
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
        bm25.invalidate()
        graph.invalidate()
        # 原始文件保留：软删除要可追溯，误删后还能拿文件重建；空间由运维脚本清理

    # ------------------------------------------------------------------ 检索
    async def search(
        self,
        query: str,
        top_k: int,
        document_ids: list[int] | None,
        *,
        mode: str | None = None,
        extra_queries: list[str] | None = None,
        graph: bool | None = None,
        expanded: bool = False,
    ) -> KbSearchOut:
        """检索：向量召回 → （可选）BM25 / 图召回 → RRF 融合 → （可选）重排。

        `extra_queries` 是改写后的问句（多轮消解 / 同义扩写）。它们**不替换**原问句，
        而是一起检索后按片段取最高余弦合并：原问句永远是一路，避免改写把问题带偏后
        连正确答案都召回不到。

        `graph` 控制图检索第三路：None 用配置默认，False 显式关闭（用于开关对比）。
        `expanded` 标记本次是否做了同义扩写，只为模块清单展示，不改检索行为。
        """
        started = time.perf_counter()
        mode = mode or settings.rag_mode
        graph_on = settings.rag_graph_enabled if graph is None else graph
        queries = [query, *(q for q in (extra_queries or []) if q and q != query)]
        pool = min(50, max(top_k, top_k * max(1, settings.rag_candidate_factor)))
        where = {"document_id": {"$in": document_ids}} if document_ids else None
        notes: list[str] = []

        candidates: dict[int, Candidate] = {}
        vec_order: list[int] = []
        vectors = await self.embedder.embed(queries)

        # ---- 第一路：向量。多条问句各查一遍，同一片段取最高余弦 ----
        for vec in vectors:
            for hit in await self.vectors.query(vec, top_k=pool, where=where):
                chunk_id = _chunk_id_of(hit.vector_id)
                if chunk_id is None:
                    continue
                cand = candidates.setdefault(chunk_id, Candidate(chunk_id=chunk_id))
                cand.vec_score = max(cand.vec_score, hit.score)
                cand.add_match("vector")
                vec_order.append(chunk_id)
        # 去重但保留首次出现的名次：同一片段被两条问句命中时，按更好的名次参与融合
        vec_order = list(dict.fromkeys(vec_order))

        # ---- 第二路：BM25（仅词面命中，不做阈值判断）----
        bm25_order: list[int] = []
        if mode != "vector":
            bm25_order = await self._bm25_recall(queries, pool, document_ids, candidates, notes)
            if bm25_order:
                # BM25 召回的片段没参与向量检索，补算余弦：阈值口径必须统一
                missing = [
                    f"ch{cid}" for cid in bm25_order if candidates[cid].vec_score == 0.0
                ]
                sims = await self.vectors.similarities(vectors[0], missing) if missing else {}
                for cid in bm25_order:
                    if candidates[cid].vec_score == 0.0:
                        candidates[cid].vec_score = sims.get(f"ch{cid}", 0.0)

        # ---- 第三路：GraphRAG 图检索（与向量/BM25 独立的一路）----
        graph_order: list[int] = []
        graph_hits_map: dict[int, GraphHit] = {}
        graph_backend = "off"
        # 图检索进融合的口径：只取前 N 条、权重低于主召回（见 config 的 graph_rrf_weight）。
        # 换成"只注入图独有片段"会更干净，但也会把 2 跳的价值一起关掉——2 跳片段通常同时
        # 被向量命中，按"独有"过滤等于永远不注入。所以保留重合片段做"一致性加权"，
        # 靠降权 + 限量保证它顶不掉向量+BM25 都认的片段（回归测试见 test_retrieval）。
        graph_inject: list[int] = []
        if graph_on:
            graph_order, graph_hits_map, graph_backend = await self._graph_recall(
                queries, pool, document_ids, candidates, notes
            )
            graph_inject = graph_order[: max(0, settings.graph_max_inject)]
            if graph_inject:
                # 图召回没参与向量检索，阈值口径要统一：补算余弦（只算真要注入的那几条）
                missing = [f"ch{cid}" for cid in graph_inject if candidates[cid].vec_score == 0.0]
                sims = await self.vectors.similarities(vectors[0], missing) if missing else {}
                for cid in graph_inject:
                    if candidates[cid].vec_score == 0.0:
                        candidates[cid].vec_score = sims.get(f"ch{cid}", 0.0)

        # ---- 融合排序 ----
        orders: list[list[int]] = []
        weights: list[float] = []
        if vec_order:
            orders.append(vec_order)
            weights.append(1.0)
        if mode != "vector" and bm25_order:
            orders.append(bm25_order)
            weights.append(1.0)
        if graph_inject:
            orders.append(graph_inject)
            weights.append(settings.graph_rrf_weight)
        if not orders:
            orders = [vec_order]
            weights = [1.0]
        fused = retriever.rrf(orders, weights=weights)
        for cid, score in fused.items():
            candidates[cid].rank_score = round(score, 6)

        ordered = sorted(
            candidates.values(),
            key=lambda c: (c.rank_score, c.vec_score),
            reverse=True,
        )

        # ---- 重排：只在候选池的前若干条上跑，失败即降级 ----
        rerank_model: str | None = None
        if mode == "hybrid_rerank" and ordered:
            rerank_pool = ordered[: min(len(ordered), max(10, top_k * 2))]
            rows = await self.repo.chunks_by_ids([c.chunk_id for c in rerank_pool])
            by_id = {r.id: r for r in rows}
            docs = [by_id[c.chunk_id].content for c in rerank_pool if c.chunk_id in by_id]
            outcome = await reranker.rerank(query, docs)
            if outcome is None:
                notes.append("重排不可用，本次按向量+关键词融合排序")
            else:
                rerank_model = outcome.model
                # order 是 docs 的下标，回填到候选上；没进重排池的保持原相对顺序
                for new_rank, idx in enumerate(outcome.order):
                    if idx >= len(rerank_pool):
                        continue
                    cand = rerank_pool[idx]
                    cand.rerank_score = outcome.scores[new_rank]
                ordered = retriever.order_by_rank(ordered)

        top = ordered[:top_k]

        # ---- 回 MySQL 取正文与文档名：Chroma 只当索引，两处文本不允许不一致 ----
        rows = await self.repo.chunks_by_ids([c.chunk_id for c in top])
        by_id = {r.id: r for r in rows}
        # 一次批量回表取文档，替代"命中一条查一次"的 N+1（top 最多 20 条）；
        # documents_by_ids 已过滤 is_deleted，软删除文档的残留向量依旧带不出来（R-08）。
        docs_map: dict[int, RagDocument] = {
            d.id: d for d in await self.repo.documents_by_ids([r.document_id for r in rows])
        }

        items: list[KbSearchHit] = []
        for cand in top:
            row = by_id.get(cand.chunk_id)
            if row is None:
                continue
            doc = docs_map.get(row.document_id)
            if doc is None:
                continue
            ghit = graph_hits_map.get(cand.chunk_id)
            items.append(
                KbSearchHit(
                    chunk_id=row.id,
                    document_id=doc.id,
                    doc_name=doc.doc_name,
                    chunk_index=row.chunk_index,
                    page_no=row.page_no,
                    score=cand.vec_score,
                    content=row.content,
                    citation=self._citation(doc, row),
                    bm25_score=cand.bm25_score or None,
                    rank_score=cand.rank_score,
                    rerank_score=cand.rerank_score,
                    matched_by=sorted(cand.matched_by),
                    graph_score=ghit.score if ghit else None,
                    graph_hops=ghit.hops if ghit else None,
                    graph_via=ghit.via if ghit else [],
                )
            )

        if not items:
            # 检索无结果 ≠ 模型失败：前者是正常业务结果（资料未覆盖），必须分开反馈（R-07）
            notes.append("知识库中没有匹配内容；这属于资料未覆盖，不代表检索服务异常")

        # 本次改写/扩写是否真实发生：expanded 由调用方标记，rewritten 看是否有额外问句
        rewritten = len(queries) > 1 and bool(extra_queries)
        manifest = modules.build_module_manifest(
            mode=mode,
            rewritten=rewritten,
            expanded=expanded,
            graph_backend=graph_backend,
            rerank=rerank_model,
            top_k=top_k,
        )

        return KbSearchOut(
            query=query,
            top_k=top_k,
            mode=mode,
            queries=queries,
            hits=items,
            took_ms=int((time.perf_counter() - started) * 1000),
            embedding=self.embedder.name,
            rerank=rerank_model,
            note="；".join(notes) or None,
            graph_backend=graph_backend,
            modules=manifest,
        )

    async def _bm25_recall(
        self,
        queries: list[str],
        pool: int,
        document_ids: list[int] | None,
        candidates: dict[int, Candidate],
        notes: list[str],
    ) -> list[int]:
        """BM25 召回：返回 chunk_id 的有序列表。索引按 fingerprint 懒加载。

        索引不可用时（超上限/建索引失败）只记 note 并返回空——混合检索退化成纯向量，
        回答质量可能下降，但不会中断服务。
        """
        try:
            fingerprint = await self.repo.chunk_fingerprint()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取分块指纹失败，跳过 BM25：%s", exc)
            notes.append("关键词索引不可用，本次仅用向量检索")
            return []
        if fingerprint[0] == 0:
            return []
        if fingerprint[0] > settings.bm25_max_chunks:
            notes.append(
                f"片段数 {fingerprint[0]} 超过关键词索引上限 {settings.bm25_max_chunks}，"
                "本次仅用向量检索"
            )
            return []

        index = bm25.get_bm25_index()
        if index.fingerprint != fingerprint:
            index.build(await self.repo.all_chunks_for_index(), fingerprint)

        order: list[int] = []
        for q in queries:
            for hit in index.search(q, pool):
                cand = candidates.setdefault(hit.chunk_id, Candidate(chunk_id=hit.chunk_id))
                cand.bm25_score = max(cand.bm25_score, hit.score)
                cand.add_match("bm25")
                order.append(hit.chunk_id)
        order = list(dict.fromkeys(order))
        if not order:
            return []

        # 文档范围过滤放在回表之后：索引里没有 document_id，硬塞进去只会让索引变脏
        if document_ids:
            rows = await self.repo.chunks_by_ids(order)
            allowed = {r.id for r in rows if r.document_id in set(document_ids)}
            order = [cid for cid in order if cid in allowed]
        return order

    async def _graph_recall(
        self,
        queries: list[str],
        pool: int,
        document_ids: list[int] | None,
        candidates: dict[int, Candidate],
        notes: list[str],
    ) -> tuple[list[int], dict[int, GraphHit], str]:
        """图检索召回：返回 (有序 chunk_id, 图证据映射, 后端名)。

        任何异常都只记 note 并降级，绝不打断问答主链路——图检索是增强项，
        不是依赖；Neo4j 挂了、实体没抽到，向量检索仍要能正常回答。
        """
        try:
            fingerprint = await self.repo.chunk_fingerprint()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取分块指纹失败，跳过图检索：%s", exc)
            notes.append("图检索不可用，本次仅用向量/关键词召回")
            return [], {}, "off"
        if fingerprint[0] == 0:
            return [], {}, "off"

        store = graph.get_graph_store()
        if store.fingerprint != fingerprint:
            rows = await self.repo.all_chunks_with_doc()
            store.build(rows, fingerprint)

        try:
            hits = store.search(queries, pool)
        except Exception as exc:  # noqa: BLE001
            logger.warning("图检索查询失败，降级：%s", exc)
            notes.append("图检索查询失败，本次仅用向量/关键词召回")
            return [], {}, "off"

        hits_map: dict[int, GraphHit] = {}
        order: list[int] = []
        for hit in hits:
            cand = candidates.setdefault(hit.chunk_id, Candidate(chunk_id=hit.chunk_id))
            cand.graph_score = hit.score
            cand.add_match("graph")
            hits_map[hit.chunk_id] = hit
            order.append(hit.chunk_id)
        order = list(dict.fromkeys(order))

        if document_ids and order:
            rows = await self.repo.chunks_by_ids(order)
            allowed = {r.id for r in rows if r.document_id in set(document_ids)}
            order = [cid for cid in order if cid in allowed]
            hits_map = {cid: h for cid, h in hits_map.items() if cid in allowed}

        if order and store.backend == "memory" and settings.neo4j_uri:
            notes.append("Neo4j 未连接，图检索使用内存图后端")
        return order, hits_map, store.backend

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
