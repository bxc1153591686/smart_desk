"""混合检索的纯函数测试：切词、BM25、RRF 融合、排序口径。

为什么这些必须测：检索质量的问题在页面上表现为"答得不太好"，很难归因到具体一环。
把"切词是否丢了英文词"、"RRF 是不是按名次算的"、"重排会不会把明显更相关的挤下去"
固定成断言，换实现时才有回归保护。
"""

from app.rag import bm25, retriever, rewrite
from app.rag.retriever import Candidate


class TestTokenize:
    def test_cjk_bigram(self):
        assert bm25.tokenize("打印机脱机") == ["打印", "印机", "机脱", "脱机"]

    def test_ascii_words_lowercased(self):
        tokens = bm25.tokenize("VPN 报错 0x00000709")
        assert "vpn" in tokens
        assert "0x00000709" in tokens

    def test_stop_chars_dropped(self):
        # "的"开头的二元组被丢掉，避免"的机""的公"这类噪声词项
        assert all("的" not in t for t in bm25.tokenize("打印机的驱动"))

    def test_single_char_query_kept(self):
        assert bm25.tokenize("卡") == ["卡"]


class TestBm25Index:
    def _index(self) -> bm25.Bm25Index:
        index = bm25.Bm25Index()
        index.build(
            [
                (1, "打印机显示脱机：关闭脱机使用打印机开关"),
                (2, "打印机卡纸时打开后盖取出纸张"),
                (3, "公司年假天数为 5 天"),
            ],
            fingerprint=(3, 3),
        )
        return index

    def test_exact_term_ranked_first(self):
        hits = self._index().search("脱机怎么恢复", 3)
        assert hits and hits[0].chunk_id == 1

    def test_oov_query_returns_empty(self):
        # 查询词全部不在索引里就返回空：不靠"猜"给结果，混淆检索失败的归因
        assert self._index().search("zzz 不存在的词", 3) == []

    def test_empty_index_is_safe(self):
        assert bm25.Bm25Index().search("打印机", 3) == []


class TestRrf:
    def test_item_first_in_both_lists_wins(self):
        scores = retriever.rrf([[1, 2, 3], [1, 3, 2]])
        assert scores[1] > scores[2] > 0

    def test_duplicate_in_one_list_counted_once(self):
        once = retriever.rrf([[1, 2]])
        twice = retriever.rrf([[1, 1, 2]])
        assert twice[1] == once[1]

    def test_ranks_not_raw_scores(self):
        # 两路名次相同则得分相同：RRF 只看名次，量纲不同的分数不会被直接相加
        assert list(retriever.rrf([[7]]).values()) == list(retriever.rrf([[9]]).values())

    def test_weight_lowers_the_route(self):
        plain = retriever.rrf([[1, 2], [3, 4]])
        weighted = retriever.rrf([[1, 2], [3, 4]], weights=[1.0, 0.5])
        assert weighted[3] == plain[3] / 2

    def test_graph_route_cannot_outrank_agreed_hits(self):
        """回归：图检索只补位，不能把向量+BM25 都命中的片段挤下去。

        线上实测过一次：图检索单独上榜的片段以等权进 RRF，把「多因素认证」挤出 top5，
        回答从"检查手机时间…"退化成"资料未覆盖"。这里把"两路都认 > 图独有"钉住。
        """
        vec = [74, 55, 56]
        bm25 = [74, 47]
        graph_only = [13, 96]
        fused = retriever.rrf([vec, bm25, graph_only], weights=[1.0, 1.0, 0.5])
        assert fused[74] > fused[13], "两路都命中的片段必须高于只有图命中的片段"


class TestOrderByRank:
    def test_cosine_gap_beats_tiny_rerank_gap(self):
        # 实测场景：余弦 0.51 vs 0.40，重排分只差 0.01 —— 不该被翻转
        better = Candidate(chunk_id=1, vec_score=0.51, rerank_score=0.150)
        worse = Candidate(chunk_id=2, vec_score=0.40, rerank_score=0.167)
        assert [c.chunk_id for c in retriever.order_by_rank([worse, better])] == [1, 2]

    def test_strong_rerank_can_promote(self):
        # 重排有真实区分度（0.9 对 0.2）时，允许它把低余弦候选提上来
        promoted = Candidate(chunk_id=1, vec_score=0.42, rerank_score=0.90)
        other = Candidate(chunk_id=2, vec_score=0.55, rerank_score=0.20)
        assert [c.chunk_id for c in retriever.order_by_rank([other, promoted])] == [1, 2]


class TestRewriteSanitize:
    def test_strips_meta_prefix_and_quotes(self):
        line = rewrite._clean_line("改写为：「公司 VPN 连不上怎么排查？」")
        assert line == "公司 VPN 连不上怎么排查？"

    def test_rejects_meta_answer(self):
        # 模型把指令复述回来时，宁可用原问句，也不能拿这段去检索
        assert rewrite._plausible("根据上文参考资料改写", "那 VPN 呢", max_len=80) is False

    def test_rejects_unchanged(self):
        assert rewrite._plausible("那 VPN 呢", "那 VPN 呢", max_len=80) is False
