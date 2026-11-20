"""评估结果 CSV 导出的测试。

导出是给答辩材料用的：一旦列错位或中文乱码，现场打开就是一张废表。
这里锁住三件事：BOM 头、列数对齐、公式注入防护。
"""

import asyncio
import csv
import io
from unittest.mock import AsyncMock, patch

from app.schemas.eval import EvalRunItemOut, EvalRunOut
from app.services.eval_service import EvalService


def test_csv_cell_guards_formula_injection():
    # Excel 会把以 = + - @ 开头的单元格当公式执行，前置单引号强制成文本
    assert EvalService._csv_cell("=cmd") == "'=cmd"
    assert EvalService._csv_cell("+1") == "'+1"
    assert EvalService._csv_cell("-1") == "'-1"
    assert EvalService._csv_cell("@x") == "'@x"
    assert EvalService._csv_cell(None) == ""
    assert EvalService._csv_cell("普通问题") == "普通问题"


def test_export_csv_shape_and_bom():
    # 用真实 schema 构造：字段一旦改名/删除，这里立刻失败，不会等到线上才 500
    item = EvalRunItemOut(
        run_id=1,
        case_id=7,
        category="直答",
        question="=危险公式",
        expected_hit="预期命中",
        min_chunks=1,
        min_docs=1,
        hit_chunks=2,
        hit_docs=1,
        top1_hit=True,
        top1_eval=True,
        passed=True,
        insufficient=False,
        grounded=True,
        manual_judge="pending",
        answer="回答\n第二行",
        error=None,
        note=None,
        citations=[{"no": 1}],
        cost_ms=123,
        model="qwen-plus",
    )
    result = EvalRunOut(
        run_name="run-1120",
        total=1,
        passed=1,
        hit_rate=1.0,
        grounded_rate=1.0,
        no_answer_rate=0.0,
        top1_rate=1.0,
        top_k=5,
        min_score=0.52,
        retrieval_mode="hybrid_rerank",
        expand_query=True,
        model="qwen-plus",
        items=[item],
    )

    service = EvalService.__new__(EvalService)  # 不连库：run_detail 打桩即可
    with patch.object(EvalService, "run_detail", new=AsyncMock(return_value=result)):
        text = asyncio.run(service.export_csv("run-1120"))

    assert text.startswith("\ufeff")  # Excel 双击中文不乱码
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    assert len(rows) == 2  # 表头 + 一条明细
    assert len(rows[0]) == len(rows[1]) == 25  # 列数必须对齐，错位的表没法用
    assert rows[1][4] == "'=危险公式"  # 注入防护落在真实行上
    assert rows[1][7] == "1"  # 最低资料：曾经漏过这一列导致后面全错位
    assert rows[1][8] == "2"  # 命中片段
    assert rows[1][9] == "1"  # 命中资料
    assert rows[1][18] == "1"  # 引用编号
    assert rows[1][22] == "5"  # K 随行落库
    assert rows[1][23] == "0.52"  # 阈值随行落库
