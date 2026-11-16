"""评估判定口径的测试。

`_passed` 决定了页面上那个百分比的含义，口径一改所有人都看不出来，
所以把三种情况固定下来：资料内达标 / 资料内不达标 / 资料外硬答。
"""

from app.models.eval import BizEvalCase, BizEvalRun
from app.services.eval_service import EvalService


def _case(min_chunks: int, min_docs: int) -> BizEvalCase:
    return BizEvalCase(
        id=1,
        question="测试问题",
        min_chunks=min_chunks,
        min_docs=min_docs,
        enabled=1,
    )


def _run(
    *, hit_chunks: int = 0, hit_docs: int = 0, insufficient: int = 0, grounded: int = 1
) -> BizEvalRun:
    return BizEvalRun(
        id=1,
        case_id=1,
        run_name="t",
        hit_chunks=hit_chunks,
        hit_docs=hit_docs,
        insufficient=insufficient,
        grounded=grounded,
    )


class TestPassed:
    def test_inside_case_meets_requirement(self):
        assert EvalService._passed(_case(2, 1), _run(hit_chunks=2, hit_docs=1)) is True

    def test_inside_case_chunks_not_enough(self):
        assert EvalService._passed(_case(2, 1), _run(hit_chunks=1, hit_docs=1)) is False

    def test_inside_case_docs_not_enough(self):
        # 片段够但都来自同一份文档：R-04 要看"多来源"，这条要拦住
        assert EvalService._passed(_case(2, 2), _run(hit_chunks=2, hit_docs=1)) is False

    def test_outside_case_admits_no_answer(self):
        assert EvalService._passed(_case(0, 0), _run(insufficient=1, grounded=0)) is True

    def test_outside_case_model_self_reports(self):
        # 检索刚好过阈值但模型自己说"资料没写"：也算正确处理
        assert EvalService._passed(_case(0, 0), _run(insufficient=0, grounded=0)) is True

    def test_outside_case_fabricated_answer(self):
        # 硬答且标了引用 = 伪造出处，这是最该被判失败的一种
        assert EvalService._passed(_case(0, 0), _run(insufficient=0, grounded=1)) is False
