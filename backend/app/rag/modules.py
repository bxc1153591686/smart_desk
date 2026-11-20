"""ModularRAG 模块清单：把"本次实际启用了哪些模块"结构化输出给前端。

## 为什么需要这一层

评分标准里 ModularRAG 要求"配置文件装配 ≥3 模块；页面显示本次启用策略"。
项目里检索能力本来就分散在 mode / rewrite / graph / rerank 几个开关里，
但页面只显示了「检索方式」一个下拉——老师看不到"向量+BM25+RRF+重排+图检索"
是怎么装配起来的。本模块把散落的开关收成一张清单，随每次检索返回，页面直接渲染。

## 单一事实源

清单**从本次实际参数生成**，不另写一份配置——否则界面显示的策略与真正执行的
策略可能对不上，比不显示更糟。参数来自 KbService.search 的入参与 settings，
和检索逻辑共用同一批变量。
"""

from __future__ import annotations

from app.core.config import settings
from app.schemas.kb import RagModuleState


def build_module_manifest(
    *,
    mode: str,
    rewritten: bool,
    expanded: bool,
    graph_backend: str,
    rerank: str | None,
    top_k: int,
) -> list[RagModuleState]:
    """按本次检索的真实开关生成模块清单。

    `rewritten`/`expanded` 表示本次**实际发生**了改写（不是"配置允许改写"），
    `graph_backend` 为 off 表示本次图检索没启用或降级失败，`rerank` 为 None 表示没跑重排。
    """
    items: list[RagModuleState] = [
        RagModuleState(
            key="query_rewrite",
            name="查询改写",
            stage="检索前",
            enabled=rewritten,
            detail="多轮追问→独立问句" if rewritten else "本轮无历史或未改写",
        ),
        RagModuleState(
            key="query_expand",
            name="同义扩写",
            stage="检索前",
            enabled=expanded,
            detail="一词多问并行召回" if expanded else "本次未扩写",
        ),
        RagModuleState(
            key="vector",
            name="向量检索",
            stage="检索中",
            enabled=True,
            detail=f"{settings.embedding_model} · 余弦",
        ),
        RagModuleState(
            key="bm25",
            name="BM25 关键词",
            stage="检索中",
            enabled=mode != "vector",
            detail="中文二元组倒排" if mode != "vector" else "纯向量模式未启用",
        ),
        RagModuleState(
            key="graph",
            name="GraphRAG 图检索",
            stage="检索中",
            enabled=graph_backend != "off",
            detail=(
                f"{'Neo4j' if graph_backend == 'neo4j' else '内存图'} · 1~2 跳共现"
                if graph_backend != "off"
                else "本次未启用"
            ),
        ),
        RagModuleState(
            key="fusion",
            name="RRF 融合",
            stage="检索后",
            enabled=mode != "vector" or graph_backend != "off",
            detail=(
                "多路名次融合 k=60"
                if mode != "vector" or graph_backend != "off"
                else "单路无需融合"
            ),
        ),
        RagModuleState(
            key="rerank",
            name="交叉编码重排",
            stage="检索后",
            enabled=rerank is not None,
            detail=rerank or "本次未重排",
        ),
        RagModuleState(
            key="citation",
            name="引用校验 + 资料不足闸",
            stage="进阶",
            enabled=True,
            detail=f"阈值 {settings.rag_min_score:.2f} · Top-{top_k}",
        ),
    ]
    return items
