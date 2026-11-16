"""BM25 关键词检索：混合检索里的"字面命中"这一路。

## 为什么自己写而不是引第三方

- **不需要词典**：中文按字符二元组切分（"打印机脱机" → 打印/印机/机脱/脱机），
  短问句上召回足够，也不用为 jieba 多背一份词典、不担心生僻词 OOV。
- **不需要改表**：MySQL 8 的中文全文检索要配 ngram 解析器，Chroma 根本没有全文索引；
  几十篇文档的量级上，进程内倒排索引构建一次 <10ms，比任何外部依赖都快。
- **向量检索补不了的东西**：型号、错误码、专有名词这类"字面唯一"的词，向量容易
  被语义近邻稀释（实测"打印机脱机"召回 0 条，标题却是"打印机卡纸"）。

## 代价与边界（如实写清楚，不藏着）

索引全量驻留内存，所以有 `bm25_max_chunks` 上限；超过上限就不建索引，检索退回纯向量，
并在结果 note 里说明——宁可少一路召回，也不让一个演示环境因内存上涨被 OOM 杀掉。

## 评分口径

标准 BM25（k1=1.5, b=0.75）。分数是**无界正数**，只在本查询内部可比，
所以它只用来排序，绝不拿去做"资料是否覆盖"的阈值判断（那个口径固定用余弦）。
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# 中文按字切段再取二元组；英文/数字按词切（允许 vpn、a100、error-500 这类形态）
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
_WORD = re.compile(r"[a-z0-9][a-z0-9._-]*")

# 单字虚词对 BM25 只有噪声没有区分度（"的""了""是"），但保留单字实词（"卡""票"）
_STOP_CHARS = frozenset("的了和与及或在是有为对把被从到就都也很更还这那你我他她它")


def tokenize(text: str) -> list[str]:
    """切词：中文二元组 + 英文数字词。查询与被检索文本必须用同一个函数。"""
    lowered = text.lower()
    tokens: list[str] = []
    for run in _CJK_RUN.findall(lowered):
        if len(run) == 1:
            if run not in _STOP_CHARS:
                tokens.append(run)
            continue
        for i in range(len(run) - 1):
            bigram = run[i : i + 2]
            if bigram[0] in _STOP_CHARS or bigram[1] in _STOP_CHARS:
                continue
            tokens.append(bigram)
    tokens.extend(_WORD.findall(lowered))
    return tokens


@dataclass(slots=True)
class Bm25Hit:
    chunk_id: int
    score: float


@dataclass(slots=True)
class Bm25Index:
    """一份可以整体重建的内存索引。重建成本低，所以不做增量更新。"""

    k1: float = 1.5
    b: float = 0.75
    fingerprint: tuple[int, int] | None = None  # (片段数, 最大 id)：变了就重建
    size: int = 0
    _postings: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    _df: dict[str, int] = field(default_factory=dict)
    _doc_len: dict[int, int] = field(default_factory=dict)
    _avg_len: float = 0.0

    def build(self, rows: list[tuple[int, str]], fingerprint: tuple[int, int]) -> None:
        postings: dict[str, list[tuple[int, int]]] = {}
        doc_len: dict[int, int] = {}
        df: dict[str, int] = {}
        for chunk_id, content in rows:
            tokens = tokenize(content)
            doc_len[chunk_id] = len(tokens)
            for term, tf in Counter(tokens).items():
                postings.setdefault(term, []).append((chunk_id, tf))
                df[term] = df.get(term, 0) + 1
        self._postings = postings
        self._df = df
        self._doc_len = doc_len
        self.size = len(rows)
        self._avg_len = (sum(doc_len.values()) / len(doc_len)) if doc_len else 0.0
        self.fingerprint = fingerprint
        logger.info("BM25 索引重建：%s 个片段、%s 个词项", self.size, len(postings))

    def search(self, query: str, top_n: int) -> list[Bm25Hit]:
        """返回得分 >0 的前 top_n 条。查询词全部 OOV 时返回空列表（不去猜）。"""
        if not self.size or top_n <= 0:
            return []
        terms = [t for t in tokenize(query) if t in self._postings]
        if not terms:
            return []
        total = self.size
        scores: dict[int, float] = {}
        for term in set(terms):
            idf = _idf(total, self._df.get(term, 0))
            for chunk_id, tf in self._postings[term]:
                dl = self._doc_len.get(chunk_id) or 1
                denom = tf + self.k1 * (1 - self.b + self.b * dl / (self._avg_len or 1.0))
                scores[chunk_id] = scores.get(chunk_id, 0.0) + idf * tf * (self.k1 + 1) / denom
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
        return [Bm25Hit(chunk_id=cid, score=round(score, 4)) for cid, score in ranked]


def _idf(total: int, df: int) -> float:
    """BM25 的 log 形式：加 1 保证 df=total 时仍为正，避免整篇都在讲的词变成负分。"""
    return math.log(1 + (total - df + 0.5) / (df + 0.5))


_index = Bm25Index()


def get_bm25_index() -> Bm25Index:
    """进程级单例：索引跟着进程走，写操作后由 KbService 调用 invalidate。"""
    return _index


def invalidate() -> None:
    """清空索引。下次检索按新 fingerprint 自动重建。"""
    global _index  # noqa: PLW0603 - 进程级单例
    _index = Bm25Index()
