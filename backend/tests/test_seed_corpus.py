"""语料本身的守卫测试（不连库、不调模型）。

为什么给"文档"写测试：阶段三把语料从 4 篇扩到 32 篇，评估结论的可信度完全建立在
两条不变式上——它们一旦被后续改动破坏，指标会给出漂亮的假数字，而没人会发现：

1. **每篇文档都能被解析并切出多块**：导进库之前就拦住"空文件/编码坏了"。
2. **资料外用例的主题不能出现在语料里**：评估里有 6 条"资料未覆盖"用例（年假、食堂、
   公积金、停车位、试用期、班车）。如果哪天补文档时顺手加了这几件事，那 6 条用例就变成
   假命题，模型答对反而被判错。这条断言就是拿来防这种"好心办坏事"的。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import REPO_ROOT
from app.rag import chunker, loader

KB_DIR = REPO_ROOT / "data" / "seed" / "kb"

# 与 deploy/sql/04、06、07 里的资料外用例一一对应
OUT_OF_CORPUS_TOPICS = ("年假", "食堂", "公积金", "停车位", "班车", "试用期", "转正", "社保")


def _docs() -> list[Path]:
    return sorted(p for p in KB_DIR.glob("*.md") if p.is_file())


def test_corpus_size_is_above_the_declared_floor() -> None:
    """README/文档里写的是"32 篇 / 99 个片段"，语料缩水了就该报错，而不是静默降级。"""
    assert len(_docs()) >= 30, "演示语料不应少于 30 篇，否则混合检索又回到饱和区间"


@pytest.mark.parametrize("path", _docs(), ids=lambda p: p.stem)
def test_each_doc_parses_and_chunks(path: Path) -> None:
    pages = loader.load_bytes(path.name, path.read_bytes())
    assert pages, f"{path.name} 未解析出内容"
    text = "\n".join(p.text for p in pages)
    assert text.startswith("# "), f"{path.name} 缺少一级标题（引用里要能看出是哪篇）"
    assert "适用范围" in text[:400], f"{path.name} 缺少「适用范围」说明"

    chunks = chunker.chunk_text(text, size=500, overlap=100)
    assert len(chunks) >= 2, f"{path.name} 只切出 {len(chunks)} 块，语料太薄"


def test_out_of_corpus_topics_are_not_covered() -> None:
    """资料外用例的主题必须仍然"没有答案"，否则那 6 条用例的判据就失效了。"""
    haystack = "\n".join(p.read_text(encoding="utf-8") for p in _docs())
    hits = [kw for kw in OUT_OF_CORPUS_TOPICS if kw in haystack]
    assert not hits, f"语料里出现了资料外用例的主题：{hits}；补齐语料后必须同步调整 04/06/07 的用例"
