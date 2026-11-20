"""GraphRAG 与 ModularRAG 模块清单的单元测试。

不依赖 MySQL/Neo4j/外部模型：直接喂内存里的假片段，验证共现图的构建、
1~2 跳召回、后端降级和模块清单的真实开关映射。锁住几个易错口径：
- 图谱 fingerprint 不变时不重建（性能）；
- 1 跳命中永远排在 2 跳之前（相关性）；
- Neo4j 配了但驱动/连接不可用时静默降级内存图（不打断问答）；
- 模块清单的 enabled 必须跟本次实参一致，不能写死。
"""

from __future__ import annotations

from unittest.mock import patch

from app.core.config import settings
from app.rag import graph as graph_mod
from app.rag import modules as modules_mod


def _store() -> graph_mod.MemoryGraphStore:
    return graph_mod.MemoryGraphStore()


def test_build_and_one_hop_recall():
    store = _store()
    rows = [
        (1, 10, "打印机卡纸的处理办法，重启打印服务并清理队列"),
        (2, 10, "打印机脱机排查：检查驱动版本和后台打印队列"),
        (3, 20, "VPN 连接失败，请检查账号与网关配置"),
    ]
    fp = (3, 3)
    store.build(rows, fp)
    assert store.size == 3
    assert store.entity_to_chunks  # 实体节点建起来了

    hits = store.search(["打印机脱机"], top_n=5)
    assert hits, "查询词命中实体后应能召回片段"
    assert hits[0].chunk_id in (1, 2), "打印机相关片段应排在 VPN 之前"
    assert all(h.hops in (1, 2) for h in hits)
    assert all(0 < h.score <= 1 for h in hits)


def test_fingerprint_unchanged_skips_rebuild():
    store = _store()
    rows = [(1, 10, "打印服务重启后队列恢复")]
    store.build(rows, (1, 1))
    original_entities = dict(store.entity_to_chunks)

    # 内容变了但 fingerprint 没变：应跳过重建（生产里意味着无写入）
    store.build([(1, 10, "完全不同的内容 VPN 网关")], (1, 1))
    assert dict(store.entity_to_chunks) == original_entities

    # fingerprint 变了：必须重建
    store.build([(1, 10, "VPN 网关配置")], (1, 2))
    assert any("vpn" in term for term in store.entity_to_chunks)


def test_two_hop_recall_when_no_direct_hit():
    store = _store()
    # "脱机" 与 "驱动" 在片段 2 共现；查询只用"驱动"时，片段 1 靠 2 跳（共现→打印机→片段1）被捞
    store.build(
        [
            (1, 10, "打印机脱机时先重启服务"),
            (2, 10, "打印机驱动版本过旧会导致脱机"),
        ],
        (2, 2),
    )
    hits = store.search(["驱动"], top_n=5)
    assert hits, "即使查询实体只直接命中一段，也应通过共现边扩展"
    assert any(h.hops == 2 for h in hits), "应存在 2 跳召回的结果"


def test_get_graph_store_falls_back_when_neo4j_unavailable():
    graph_mod.invalidate()  # 先清理，避免 patch 影响 invalidate 内的 isinstance
    with (
        patch.object(settings, "neo4j_uri", "bolt://127.0.0.1:1"),
        patch.object(
            graph_mod, "Neo4jGraphStore", side_effect=RuntimeError("connect refused")
        ),
    ):
        store = graph_mod.get_graph_store()
    assert store.backend == "memory", "Neo4j 不可用时应降级为内存图，不抛异常"
    graph_mod.invalidate()


def test_module_manifest_reflects_actual_switches():
    items = modules_mod.build_module_manifest(
        mode="hybrid_rerank",
        rewritten=True,
        expanded=False,
        graph_backend="memory",
        rerank="gte-rerank-v2",
        top_k=5,
    )
    by_key = {m.key: m for m in items}
    assert by_key["query_rewrite"].enabled is True
    assert by_key["query_expand"].enabled is False
    assert by_key["graph"].enabled is True
    assert "内存图" in by_key["graph"].detail
    assert by_key["rerank"].enabled is True
    assert by_key["citation"].enabled is True

    # 全关场景：图关 + 纯向量 + 无重排
    off = modules_mod.build_module_manifest(
        mode="vector",
        rewritten=False,
        expanded=False,
        graph_backend="off",
        rerank=None,
        top_k=5,
    )
    off_by_key = {m.key: m for m in off}
    assert off_by_key["graph"].enabled is False
    assert off_by_key["rerank"].enabled is False
    assert off_by_key["fusion"].enabled is False
