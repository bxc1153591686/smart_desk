"""RAG 生成段的纯函数测试：引用解析、上下文组装、资料不足判定。

这些是"答错了很难被发现"的地方——引用错位或阈值判反，页面上看不出来，
只有对着一片段核对才发现。所以用测试把口径固定住。
"""

from app.rag import pipeline
from app.schemas.kb import KbSearchHit


def _hit(chunk_id: int, score: float, doc: str = "网络与VPN故障处理指引.md", index: int = 0):
    return KbSearchHit(
        chunk_id=chunk_id,
        document_id=1,
        doc_name=doc,
        chunk_index=index,
        page_no=None,
        score=score,
        content=f"片段 {chunk_id} 的正文",
        citation=f"{doc} #{index}",
    )


class TestIsInsufficient:
    def test_no_hits_is_insufficient(self):
        assert pipeline.is_insufficient([]) is True

    def test_below_threshold(self):
        assert pipeline.is_insufficient([_hit(1, 0.44)]) is True

    def test_above_threshold(self):
        assert pipeline.is_insufficient([_hit(1, 0.63)]) is False

    def test_best_hit_decides_not_average(self):
        # 判据是"最好的那条够不够"，不是平均：一条 0.9 撑得住，一条 0.3 拉不垮
        assert pipeline.is_insufficient([_hit(1, 0.90), _hit(2, 0.30)]) is False
        assert pipeline.is_insufficient([_hit(1, 0.40), _hit(2, 0.30)], min_score=0.52) is True

    def test_order_does_not_matter(self):
        # 混合检索/重排会改排序：判断"有没有资料"不能因为排序变化而翻转。
        # 历史实现看 hits[0]，重排把低余弦片段排到第一时就会误判成"资料不足"。
        hits = [_hit(1, 0.40), _hit(2, 0.90)]
        assert pipeline.is_insufficient(hits) is False


class TestParseCitations:
    def test_maps_number_to_hit(self):
        hits = [_hit(11, 0.7, index=3), _hit(12, 0.6, index=4)]
        cites = pipeline.parse_citations("先看网关 [1]，再看证书 [2]。", hits)
        assert [c.chunk_id for c in cites] == [11, 12]
        assert cites[0].label == "网络与VPN故障处理指引.md #3"

    def test_out_of_range_dropped(self):
        # 模型编出 [7]：直接丢，不做"就近映射"——错位的引用比没有引用更难核对
        hits = [_hit(11, 0.7)]
        cites = pipeline.parse_citations("结论 [1]，另外参见 [7]。", hits)
        assert len(cites) == 1
        assert cites[0].no == 1

    def test_duplicate_kept_once_in_order(self):
        hits = [_hit(11, 0.7), _hit(12, 0.6)]
        cites = pipeline.parse_citations("[2] 先说 [1]，再说一次 [2]", hits)
        assert [c.no for c in cites] == [2, 1]

    def test_excerpt_truncated(self):
        hit = _hit(11, 0.7)
        hit.content = "长" * 500
        cites = pipeline.parse_citations("[1]", [hit])
        assert len(cites[0].excerpt) == 300


class TestComposeMessages:
    def test_history_citations_stripped(self):
        # 历史回答里的 [1] 与当前资料的编号不是一套，留着会让模型跟着错引
        msgs = pipeline.compose_messages(
            "那 VPN 呢？",
            [_hit(11, 0.7)],
            history=[
                {"role": "user", "content": "共享盘怎么映射？"},
                {"role": "assistant", "content": "先 ping [1]，再映射。"},
            ],
        )
        assert msgs[0]["role"] == "system"
        assert "[1]" not in msgs[3]["content"]
        assert msgs[-1] == {"role": "user", "content": "那 VPN 呢？"}

    def test_context_carries_number_and_score(self):
        ctx = pipeline.build_context([_hit(11, 0.7123, index=4)])
        assert "[1]" in ctx
        assert "0.71" in ctx
        assert "#4" in ctx


class TestInsufficientAnswer:
    def test_no_model_call_and_has_note(self):
        ans = pipeline.insufficient_answer([_hit(1, 0.37)])
        assert ans.insufficient is True
        assert ans.grounded is False
        assert ans.citations == []
        assert "0.37" in (ans.note or "")
        assert "未覆盖" in ans.answer
