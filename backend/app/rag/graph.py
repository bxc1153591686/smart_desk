"""GraphRAG：知识图谱构建 + 图检索（向量之外的独立一路）。

## 这一路解决什么问题

向量检索比"语义像不像"，BM25 比"字面有没有"，图检索比"概念连不连"：
查询里的关键词命中图谱节点后，沿**共现边**走一跳，能召回"没直接出现查询词、
但讨论的是同一件事"的片段。例：问「打印机脱机」，某段写的是"驱动版本过旧导致
后台队列停滞"——两段没有共同关键词，但"打印机"与"驱动/队列"在同一批文档里
反复共现，图就能把这段捞出来。

## 双后端（为什么默认内存图）

- `Neo4jGraphStore`：配了 `NEO4J_URI` 且装了 `neo4j` 驱动时走真实图数据库，
  节点/关系用 Cypher MERGE，检索用多跳 MATCH——这是答辩讲"GraphRAG + Neo4j"的实体证据。
- `MemoryGraphStore`：没有 Neo4j（本地演示环境通常没有）时自动降级，
  用纯 Python 邻接表跑同一套共现图算法，结果口径一致，演示不中断。
  降级会写进 `KbSearchOut.note`，不假装自己在用 Neo4j。

## 图谱结构

三类节点/边（都从 rag_chunk 现算，不落新表）：
- `(entity)-[:MENTIONS]->(chunk)`：实体出现在片段里
- `(entity)-[:CO_OCCUR {w}]->(entity)`：两个实体在同一片段共现，w 为共现次数
- `(chunk)-[:NEXT]->(chunk)`：同文档相邻片段（用于图证据的可解释展示）

查询走 1 跳（实体直接命中片段）与 2 跳（实体→共现实体→片段）两档，
分数只用于**本路内部排序**，进入 RRF 后与向量/BM25 一样只看名次——
量纲不同的分数不能相加，理由见 retriever.py。
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.core.config import settings
from app.rag.bm25 import tokenize

logger = logging.getLogger(__name__)

# 英文/数字词直接当实体（型号、错误码、系统名这类"字面唯一"的词最有区分度）
_WORD = re.compile(r"[a-z0-9][a-z0-9._-]*")
# 中文二元组里过滤掉这些高频虚词打头/收尾的组合，避免"的文""了系"之类噪声节点
_STOP = frozenset("的了和与及或在是有为对把被从到就都也很更还这那你我他她它以及对于 through")


@dataclass(slots=True)
class GraphHit:
    chunk_id: int
    score: float
    hops: int
    via: list[str] = field(default_factory=list)  # 命中的实体（展示用，证明"为什么捞到它"）


def extract_entities(text: str, top_n: int = 10) -> list[str]:
    """从一个片段里抽候选实体：英文词 + 中文二元组，按词频取前 top_n。

    复用 bm25.tokenize 保证"查询与文档同一套切法"，但过滤掉纯虚词组合。
    中文二元组（如"打印""印机""卡纸"）粒度碎，单个看不出语义，作为图的节点
    却正好——共现边把它们连成概念簇，2 跳召回正是靠这个簇。
    """
    counts: Counter[str] = Counter()
    for token in tokenize(text):
        if len(token) == 2 and (token[0] in _STOP or token[1] in _STOP):
            continue
        counts[token] += 1
    for token in _WORD.findall(text.lower()):
        if len(token) >= 2:
            counts[token] += 1
    return [term for term, _ in counts.most_common(top_n)]


class MemoryGraphStore:
    """进程内共现图。fingerprint 变了才重建，避免每次提问都扫全库。"""

    backend = "memory"

    def __init__(self) -> None:
        self.fingerprint: tuple[int, int] | None = None
        self.entity_to_chunks: dict[str, list[int]] = defaultdict(list)
        self.co_occur: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        self.chunk_entities: dict[int, list[str]] = {}
        self.chunk_next: dict[int, int] = {}
        self.size = 0

    def build(
        self,
        rows: list[tuple[int, int, str]],  # (chunk_id, document_id, content)
        fingerprint: tuple[int, int],
    ) -> None:
        if self.fingerprint == fingerprint:
            return
        max_entities = settings.graph_max_entities
        entity_df: Counter[str] = Counter()
        per_chunk: dict[int, list[str]] = {}
        for chunk_id, _doc_id, content in rows:
            terms = extract_entities(content)
            per_chunk[chunk_id] = terms
            entity_df.update(set(terms))

        # 只保留 df 最高的实体：长尾实体只出现在一段里，没有共现边可走，留着纯占内存
        keep = {term for term, _ in entity_df.most_common(max_entities)}
        self.entity_to_chunks = defaultdict(list)
        self.co_occur = defaultdict(lambda: defaultdict(float))
        self.chunk_entities = {}
        self.chunk_next = {}
        prev_by_doc: dict[int, int] = {}
        for chunk_id, doc_id, _content in rows:
            terms = [t for t in per_chunk.get(chunk_id, []) if t in keep]
            self.chunk_entities[chunk_id] = terms
            for term in terms:
                self.entity_to_chunks[term].append(chunk_id)
            for i, a in enumerate(terms):
                for b in terms[i + 1 :]:
                    self.co_occur[a][b] += 1.0
                    self.co_occur[b][a] += 1.0
            prev = prev_by_doc.get(doc_id)
            if prev is not None:
                self.chunk_next[prev] = chunk_id
            prev_by_doc[doc_id] = chunk_id
        self.size = len(rows)
        self.fingerprint = fingerprint
        logger.info("图谱重建：%s 片段、%s 实体", self.size, len(keep))

    def search(self, queries: list[str], top_n: int) -> list[GraphHit]:
        if not self.size:
            return []
        query_terms: list[str] = []
        for q in queries:
            for term in extract_entities(q, top_n=14):
                if term in self.entity_to_chunks and term not in query_terms:
                    query_terms.append(term)
        if not query_terms:
            return []

        scores: dict[int, float] = defaultdict(float)
        via: dict[int, list[str]] = defaultdict(list)
        hops: dict[int, int] = {}

        # 1 跳：查询实体直接出现的片段
        for term in query_terms:
            for chunk_id in self.entity_to_chunks[term]:
                scores[chunk_id] += 1.0
                via[chunk_id].append(term)
                hops[chunk_id] = 1

        # 2 跳：查询实体 → 共现实体 → 片段。衰减 0.4，保证 1 跳永远优先。
        seen_pairs: set[tuple[str, str]] = set()
        for term in query_terms:
            neighbours = sorted(
                self.co_occur.get(term, {}).items(), key=lambda kv: kv[1], reverse=True
            )[: settings.graph_neighbours]
            for other, weight in neighbours:
                if (term, other) in seen_pairs:
                    continue
                seen_pairs.add((term, other))
                bonus = 0.4 * min(1.0, math.log1p(weight) / 2)
                neighbour_chunks = self.entity_to_chunks.get(other, [])[
                    : settings.graph_neighbour_chunks
                ]
                for chunk_id in neighbour_chunks:
                    scores[chunk_id] += bonus
                    hops.setdefault(chunk_id, 2)
                    if len(via[chunk_id]) < 5:
                        via[chunk_id].append(f"{term}→{other}")

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
        best = ranked[0][1] if ranked else 1.0
        return [
            GraphHit(
                chunk_id=cid,
                score=round(score / best, 4),
                hops=hops[cid],
                via=via[cid][:5],
            )
            for cid, score in ranked
        ]

    def stats(self) -> dict:
        return {
            "backend": self.backend,
            "chunks": self.size,
            "entities": len(self.entity_to_chunks),
            "co_occur_edges": sum(len(v) for v in self.co_occur.values()),
        }


class Neo4jGraphStore(MemoryGraphStore):
    """真实 Neo4j 后端：写入节点/关系，用 Cypher 做 1~2 跳查询。

    没配 URI 或驱动没装时不会被选中（见 get_graph_store）。连接失败时由调用方
    KbService 捕获并降级——不让图数据库故障拖垮问答主链路。
    """

    backend = "neo4j"

    def __init__(self, uri: str, user: str, password: str) -> None:
        super().__init__()
        from neo4j import GraphDatabase  # noqa: PLC0415 - 可选依赖，缺失时由调用方降级

        self._driver = GraphDatabase.driver(uri, auth=(user, password))

    def build(self, rows: list[tuple[int, int, str]], fingerprint: tuple[int, int]) -> None:  # noqa: C901
        if self.fingerprint == fingerprint:
            return
        with self._driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
            for chunk_id, doc_id, content in rows:
                terms = extract_entities(content)
                session.run(
                    "MERGE (c:Chunk {id: $cid}) SET c.doc=$doc, c.content=$content",
                    cid=chunk_id,
                    doc=doc_id,
                    content=content[:500],
                )
                for term in terms:
                    session.run(
                        "MERGE (e:Entity {name: $name}) "
                        "MERGE (e)-[:MENTIONS]->(c:Chunk {id: $cid})",
                        name=term,
                        cid=chunk_id,
                    )
                for i, a in enumerate(terms):
                    for b in terms[i + 1 :]:
                        session.run(
                            "MATCH (a:Entity {name:$a}), (b:Entity {name:$b}) "
                            "MERGE (a)-[r:CO_OCCUR]-(b) SET r.w = coalesce(r.w,0) + 1",
                            a=a,
                            b=b,
                        )
        super().build(rows, fingerprint)

    def search(self, queries: list[str], top_n: int) -> list[GraphHit]:
        terms: list[str] = []
        for q in queries:
            for term in extract_entities(q, top_n=14):
                if term not in terms:
                    terms.append(term)
        if not terms:
            return []
        cypher = (
            "MATCH (e:Entity)<-[:MENTIONS]-(c:Chunk) "
            "WHERE e.name IN $terms "
            "RETURN c.id AS cid, count(*) AS score, 1 AS hops LIMIT $n"
        )
        with self._driver.session() as session:
            direct = session.run(cypher, terms=terms, n=top_n).data()
        if not direct:
            cypher2 = (
                "MATCH (e:Entity)-[:CO_OCCUR]-(other:Entity)<-[:MENTIONS]-(c:Chunk) "
                "WHERE e.name IN $terms "
                "RETURN c.id AS cid, count(*) AS score, 2 AS hops LIMIT $n"
            )
            with self._driver.session() as session:
                direct = session.run(cypher2, terms=terms, n=top_n).data()
        best = max((r["score"] for r in direct), default=1) or 1
        return [
            GraphHit(chunk_id=int(r["cid"]), score=round(r["score"] / best, 4), hops=r["hops"])
            for r in direct
        ]

    def close(self) -> None:
        self._driver.close()


_store: MemoryGraphStore | None = None


def get_graph_store() -> MemoryGraphStore:
    """按配置选后端：配了 Neo4j 就用，连不上/驱动缺失自动落到内存图。"""
    global _store  # noqa: PLW0603 - 进程级单例，与 BM25 索引同一套路
    if _store is not None:
        return _store
    if settings.neo4j_uri:
        try:
            _store = Neo4jGraphStore(
                settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password
            )
            return _store
        except Exception as exc:  # noqa: BLE001 - 可选依赖/连接失败都要静默降级
            logger.warning("Neo4j 不可用（%s），图检索降级为内存图", exc)
    _store = MemoryGraphStore()
    return _store


def invalidate() -> None:
    """知识库写操作后清空后端实例（含 Neo4j 连接），下次检索按 fingerprint 重建/重连。"""
    global _store  # noqa: PLW0603
    if isinstance(_store, Neo4jGraphStore):
        try:
            _store.close()
        except Exception:  # noqa: BLE001, S110
            pass
    _store = None
