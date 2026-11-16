"""分块与加载的纯函数单测。

重点不是"能切出几块"，而是三个容易出事的性质：
1. 不丢内容（片段拼起来能覆盖原文，字符偏移与原文对得上）；
2. 不死循环（overlap ≥ size 这种非法参数也不能挂住线程）；
3. 不切碎句子（除非单句本身就超过块长）。
"""

from app.rag.chunker import chunk_text, normalize
from app.rag.loader import load_bytes


def test_empty_text_returns_nothing() -> None:
    assert chunk_text("   \n\n  ", size=100, overlap=10) == []


def test_short_text_is_single_chunk() -> None:
    chunks = chunk_text("打印机卡纸时先打开后盖取出纸张。", size=500, overlap=100)
    assert len(chunks) == 1
    assert chunks[0].index == 0
    assert chunks[0].content == "打印机卡纸时先打开后盖取出纸张。"
    assert chunks[0].char_start == 0


def test_offsets_point_back_to_source() -> None:
    text = normalize("第一段内容。\n\n第二段内容稍微长一点，用来验证偏移。\n\n第三段。")
    chunks = chunk_text(text, size=20, overlap=5)
    assert len(chunks) >= 2
    for c in chunks:
        assert text[c.char_start : c.char_end] == c.content


def test_overlap_repeats_boundary_sentences() -> None:
    """重叠的用途：相邻块共享尾部 1~2 句，避免步骤被切断后读不通。"""
    text = "。".join(f"第{i}步操作说明" for i in range(1, 21)) + "。"
    chunks = chunk_text(text, size=60, overlap=20)
    assert len(chunks) > 1
    first_tail = chunks[0].content[-15:]
    assert first_tail in chunks[1].content


def test_illegal_overlap_does_not_hang() -> None:
    """overlap ≥ size 会让人原地打转，必须被夹紧且仍能切完。"""
    text = "。".join(f"句子{i}" for i in range(30)) + "。"
    chunks = chunk_text(text, size=50, overlap=999)
    assert len(chunks) > 1
    assert all(len(c.content) <= 50 for c in chunks)


def test_long_sentence_is_hard_split() -> None:
    """单句超长（无标点）时按长度硬切，否则这一块永远超过块长。"""
    text = "无" * 260
    chunks = chunk_text(text, size=100, overlap=10)
    assert len(chunks) >= 3
    assert all(len(c.content) <= 100 for c in chunks)
    assert sum(len(c.content) for c in chunks) >= len(text)


def test_no_chunk_exceeds_size() -> None:
    text = "".join(f"第{i}条：这是一段用于测试分块长度的说明文字。" for i in range(40))
    for size in (100, 200, 500):
        chunks = chunk_text(text, size=size, overlap=size // 5)
        assert chunks
        assert max(len(c.content) for c in chunks) <= size


def test_index_is_contiguous() -> None:
    text = "。".join(f"第{i}条说明" for i in range(1, 40)) + "。"
    chunks = chunk_text(text, size=80, overlap=20)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_normalize_strips_and_collapses() -> None:
    assert normalize("a  \r\n\r\n\r\n\r\nb\t\n") == "a\n\nb"


def test_loader_decodes_gbk_txt() -> None:
    """Windows 导出的 txt 常是 GBK：解不出来就整篇 500，那样太脆。"""
    pages = load_bytes("说明.txt", "中文内容测试".encode("gb18030"))
    assert len(pages) == 1
    assert pages[0].text == "中文内容测试"
    assert pages[0].page_no is None


def test_loader_rejects_unknown_extension() -> None:
    from app.core.exceptions import BizException, ErrorCode

    try:
        load_bytes("数据.xlsx", b"xx")
    except BizException as exc:
        assert exc.code == ErrorCode.KB_UNSUPPORTED_FILE
    else:  # pragma: no cover
        raise AssertionError("未知格式应被拒绝")
