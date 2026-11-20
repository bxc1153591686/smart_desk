"""检索融合：把多路召回（向量 / BM25 / 多个改写问句）合成一个候选序列。

## 为什么用 RRF 而不是加权分数相加

向量的余弦相似度落在 [-1,1]、BM25 是无界正数、重排分是 [0,1] 的相关性——三者量纲不同，
"0.7×余弦 + 0.3×BM25" 里的 0.3 没有任何可解释的含义，换一批数据就得重调。

RRF（Reciprocal Rank Fusion）只用**名次**：`score = Σ 1/(k + rank)`，k 取 60（原论文值）。
好处是无需归一化、对某一路的分数尺度不敏感、两路都把同一条排第一时它自然胜出；
代价是丢掉了"领先多少"的信息——在候选池只有十几条的规模下，这个损失可以接受。

## 阈值口径为什么不跟着换

`rag_min_score` 是**余弦**口径（S6 实测校准的 0.52）。融合/重排只改排序，不改这个口径：
- 排序用 `rank_score`（RRF 或重排分）；
- 判断"资料是否覆盖"用候选里最高的余弦（`best_score`），见 pipeline.is_insufficient。

如果拿 RRF 分（量级 0.01~0.03）去比 0.52，所有问题都会被判成"资料不足"；
如果拿重排分去比，历史评估结果就和新结果不可比了。两者都不能要。
"""

from __future__ import annotations

from dataclasses import dataclass, field

RRF_K = 60


@dataclass(slots=True)
class Candidate:
    """一条候选片段：保留各路的原始证据，排序分单独累加。"""

    chunk_id: int
    vec_score: float = 0.0  # 与查询（或改写后查询）的最高余弦
    bm25_score: float = 0.0  # 最高 BM25 分，仅用于展示与排查
    rank_score: float = 0.0  # RRF 融合分，仅用于排序
    rerank_score: float | None = None
    graph_score: float | None = None  # 图检索得分，仅本路内部可比，不进阈值判断
    matched_by: set[str] = field(default_factory=set)  # {"vector"} / {"bm25"} / {"graph"}

    def add_match(self, source: str) -> None:
        self.matched_by.add(source)


def rrf(
    lists: list[list[int]], k: int = RRF_K, weights: list[float] | None = None
) -> dict[int, float]:
    """多路有序 id 列表 → RRF 分。同一路里的重复 id 只算第一次出现。

    `weights` 逐路给权重，缺省等权。为什么需要它：各路的名次口径不同，可信度也不同。
    图检索的名次来自"实体共现有多密"，与"语义有多像"不是一回事；等权放进 RRF 时，
    一条只被图捞到的片段足以把向量+关键词都认的片段挤出 top-k——实测过一次，
    正确段落被挤出后回答从"检查手机时间…"退化成"资料未覆盖"。图检索是增强项，
    权重必须低于主召回，见 KbService.search 的融合段。
    """
    scores: dict[int, float] = {}
    for idx, ids in enumerate(lists):
        weight = 1.0 if not weights else (weights[idx] if idx < len(weights) else 1.0)
        seen: set[int] = set()
        for rank, chunk_id in enumerate(ids, start=1):
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight * (1.0 / (k + rank))
    return scores


def best_score(candidates: list[Candidate]) -> float:
    """判断资料是否覆盖的口径：候选里最高的余弦。空候选返回 0。"""
    return max((c.vec_score for c in candidates), default=0.0)


def order_by_rank(candidates: list[Candidate]) -> list[Candidate]:
    """最终排序：`余弦 + 重排分` 相加，再以 RRF、余弦兜底。

    为什么不"纯按重排分"排（实测踩过）：gte-rerank-v2 在这批中文短片段上的分数区间
    只有 0.13~0.17，候选之间差 0.01——这种量级的差异更像噪声，却足以把余弦 0.51 的
    正确片段挤到第 4 位。两个分数都是 0~1 的相关性尺度，直接相加后，余弦差 0.11
    对应 0.11 分，重排差 0.01 只对应 0.01 分，重排就只能"在余弦接近时做微调"，
    而真正有区分度的重排（比如 0.9 对 0.2）依然能翻转排序。

    一句话：重排负责在近似候选之间分胜负，余弦负责保证"明显更相关的不会被挤下去"。
    """
    return sorted(
        candidates,
        key=lambda c: (
            c.vec_score + (c.rerank_score or 0.0),
            c.rank_score,
            c.vec_score,
        ),
        reverse=True,
    )
