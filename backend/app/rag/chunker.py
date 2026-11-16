"""分块：把长文本切成带字符偏移的片段。

## 为什么默认 500 / 100

- **500 字**：本项目语料是 IT 服务台的操作类文档，一个完整的故障处理流程（现象 →
  排查 → 处置 → 验证）通常在 300~600 字。500 大致等于"一个可独立回答问题的单元"；
  再小会把步骤切断（检索命中"第 3 步"，回答时却缺前两步前提），再大则一个块里混进
  多个主题，向量被平均掉、相似度区分度下降。
- **100 字重叠**：约等于 1~2 个句子，作用是防止关键句子恰好落在切分点被劈成两半。
  重叠不做成"字符级滑窗"，而是在**句子边界**上回退——字符级重叠会产生以半个词开头的
  片段，既污染向量也让人工核对引用时读不通。

## 切分策略

按 `。！？；` 与换行先切成"原子句"，超长句再按长度硬切，然后贪心打包到 size。
好处是每块尽量落在语义边界上；代价是块长会略小于 size（宁可短，不切断句子）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 句子终止符：中文标点 + 换行。英文句点不单列——技术文档里 3.2.1、10.0.0.1 太多，
# 按 '.' 切会把 IP 和版本号切碎。英文句子仍会被换行或中文标点兜住，实践上够用。
_SENT_END = "。！？；!?;\n"
_BLANK_LINES = re.compile(r"\n{3,}")


@dataclass(frozen=True, slots=True)
class Chunk:
    index: int
    content: str
    char_start: int
    char_end: int

    @property
    def token_count(self) -> int:
        """粗略 token 估算：中文约 1 字 1 token，英文约 4 字符 1 token。

        只是给 rag_chunk.token_count 一个量级参考（用于评估上下文预算），
        不追求与具体 tokenizer 对齐——真要精确得引 tiktoken，为此加依赖不值。
        """
        cjk = sum(1 for ch in self.content if "\u4e00" <= ch <= "\u9fff")
        return cjk + (len(self.content) - cjk) // 4


def normalize(text: str) -> str:
    """统一换行、去掉行尾空白、压缩连续空行。

    不做全角转半角之类的"清洗"：知识库文档里的全角符号往往是有意的排版，
    擅自转换会让引用核对时和原文对不上。
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ")
    lines = [line.rstrip() for line in text.split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip("\n")


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    """切成句子级 span，标点归属前一句。"""
    spans: list[tuple[int, int]] = []
    start = 0
    for i, ch in enumerate(text):
        if ch in _SENT_END:
            end = i + 1
            if end > start:
                spans.append((start, end))
            start = end
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def _atoms(text: str, size: int) -> list[tuple[int, int]]:
    """原子单元：句子；单句超过 size 时按长度硬切，避免打包循环死锁。"""
    atoms: list[tuple[int, int]] = []
    for start, end in _sentence_spans(text):
        while end - start > size:
            atoms.append((start, start + size))
            start += size
        if end > start:
            atoms.append((start, end))
    return atoms


def chunk_text(text: str, size: int = 500, overlap: int = 100) -> list[Chunk]:
    """把文本切成片段。size/overlap 为字符数（中文场景下字符比 token 直观）。"""
    if size <= 0:
        raise ValueError("chunk_size 必须为正数")
    # overlap 必须小于 size，否则下一块起点不会前进 → 死循环。这里夹紧而不是报错：
    # 参数来自前端/接口，夹紧能保证"最坏情况仍可切分"，同时下面用 k 兜底前进。
    overlap = max(0, min(overlap, size // 2))

    norm = normalize(text)
    if not norm.strip():
        return []

    atoms = _atoms(norm, size)
    chunks: list[Chunk] = []
    i = 0
    total = len(atoms)
    while i < total:
        start = atoms[i][0]
        k = i
        while k < total and atoms[k][1] - start <= size:
            k += 1
        end = atoms[k - 1][1]

        piece = norm[start:end]
        lead = len(piece) - len(piece.lstrip())
        trail = len(piece) - len(piece.rstrip())
        content = piece.strip()
        if content:
            chunks.append(
                Chunk(
                    index=len(chunks),
                    content=content,
                    char_start=start + lead,
                    char_end=end - trail,
                )
            )

        if k >= total:
            break
        # 在句子边界回退，凑够约 overlap 字的重叠；至少前进一个原子，防止原地打转
        nxt = k
        while nxt - 1 > i and (end - atoms[nxt - 1][0]) <= overlap:
            nxt -= 1
        i = nxt if nxt > i else k
    return chunks
