"""把生效 FAQ 作为一类高精度知识源接入问答检索。

为什么单独一个模块而不写进 KbService：
1. FAQ 存在 biz_faq_version，不是 rag_document/rag_chunk，走同一套向量索引需要
   造假的 document_id/chunk_id，反而污染评估口径（评估用例的 expected_doc 只认知识库文档）。
2. 问答链路（chat_service / agents.runtime / agents.tools）在拿到 KbSearchOut.hits 后
   统一 merge 本模块结果；评估服务不调用 merge，历史评估结论保持可比。

打分的口径与知识库一致：同一个 embedder、余弦相似度、同一个 RAG_MIN_SCORE 阈值。
FAQ 条目只有几十条，全量向量化一次的成本远低于一次模型生成，不做增量索引。
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.rag.embedder import get_embedder
from app.repositories.faq_repo import FaqRepository
from app.schemas.kb import KbSearchHit

logger = logging.getLogger(__name__)


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


async def search_faq(query: str, db: AsyncSession, top_k: int) -> list[KbSearchHit]:
    """按余弦召回生效 FAQ；失败一律降级为空，绝不让 FAQ 拖垮知识问答。"""
    try:
        versions = await FaqRepository(db).all_current_versions()
        if not versions:
            return []
        embedder = get_embedder()
        texts = [f"{v.title}\n{v.content}" for v in versions]
        vectors = await embedder.embed([query, *texts])
        qv = vectors[0]
        scored = sorted(
            ((_cosine(qv, vec), v) for vec, v in zip(vectors[1:], versions, strict=False)),
            key=lambda pair: pair[0],
            reverse=True,
        )
        hits: list[KbSearchHit] = []
        for score, v in scored[:top_k]:
            if score < settings.rag_min_score:
                break
            # 负 id 与 rag_chunk 自增 id 不会撞；引用里能看出是 FAQ，前端不会误跳文档详情
            synthetic_id = -(v.id or 0)
            hits.append(
                KbSearchHit(
                    chunk_id=synthetic_id,
                    document_id=synthetic_id,
                    doc_name=f"FAQ：{v.title}",
                    chunk_index=v.version_no,
                    score=round(score, 4),
                    content=v.content,
                    citation=f"常见问题「{v.title}」v{v.version_no}",
                    matched_by=["faq"],
                )
            )
        return hits
    except Exception as exc:  # noqa: BLE001 - FAQ 是增强项，异常必须降级
        logger.warning("FAQ 检索降级：%s", exc)
        return []


def merge_faq_hits(
    kb_hits: list[KbSearchHit], faq_hits: list[KbSearchHit], top_k: int
) -> list[KbSearchHit]:
    """按余弦统一排序后截断，FAQ 与知识库片段在同一个引用序列里竞争名次。"""
    if not faq_hits:
        return kb_hits[:top_k]
    return sorted([*kb_hits, *faq_hits], key=lambda h: h.score, reverse=True)[:top_k]
