"""问答评估出入参。

`min_chunks = 0` 是"资料外用例"的标记：最低来源要求 0 个片段，意思正是"应当查不到"。
评估口径靠这一个字段区分两类用例，不再单独加 expect_no_answer 列。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class EvalCaseIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    expected_hit: str | None = Field(
        default=None, max_length=1000, description="预期命中哪些资料/知识点"
    )
    expected_doc: str | None = Field(
        default=None,
        max_length=200,
        description="预期排序第一的文档名（子串匹配）。填了才统计「首位命中率」",
    )
    min_chunks: int = Field(default=1, ge=0, le=10, description="0 表示资料外用例（应查不到）")
    min_docs: int = Field(default=1, ge=0, le=10)
    category: str | None = Field(default=None, max_length=50, description="直答 / 改写 / 资料外")
    enabled: int = Field(default=1, ge=0, le=1)


class EvalCaseOut(BaseModel):
    id: int
    question: str
    expected_hit: str | None = None
    expected_doc: str | None = None
    min_chunks: int = 1
    min_docs: int = 1
    category: str | None = None
    enabled: int = 1
    create_at: datetime

    # 最近一次运行的速览：列表页不用点进去就能看到"这条现在什么状态"
    last_hit_chunks: int | None = None
    last_hit_docs: int | None = None
    last_manual_judge: str | None = None
    last_run_at: datetime | None = None


class EvalRunIn(BaseModel):
    run_name: str | None = Field(default=None, max_length=64, description="不传则按时间生成")
    case_ids: list[int] | None = Field(default=None, description="指定用例；不传表示全部启用用例")
    # 参数随运行落库：换 K / 阈值 / 检索方式的结果不可比，必须能在列表里区分
    top_k: int | None = Field(default=None, ge=1, le=20, description="不传用配置值")
    min_score: float | None = Field(default=None, ge=0, le=1, description="不传用配置值")
    retrieval_mode: Literal["vector", "hybrid", "hybrid_rerank"] | None = Field(
        default=None, description="不传用配置值"
    )
    expand_query: bool = Field(default=False, description="是否启用同义扩写（改写类用例更吃这个）")


class EvalRunItemOut(BaseModel):
    run_id: int = Field(description="本次结果行 id，人工判定按它提交")
    case_id: int
    question: str
    category: str | None = None
    expected_hit: str | None = None
    min_chunks: int = 1
    min_docs: int = 1
    hit_chunks: int = 0
    hit_docs: int = 0
    top1_hit: bool = Field(default=False, description="排序第一的片段是否来自预期文档")
    top1_eval: bool = Field(default=False, description="本次是否计算了首位命中（false 表示未测）")
    passed: bool = Field(description="自动判定：资料内用例看命中数，资料外用例看是否明说没资料")
    insufficient: bool = False
    grounded: bool = False
    answer: str | None = None
    citations: list[dict] | None = None
    manual_judge: str = "pending"
    cost_ms: int | None = None
    model: str | None = None
    note: str | None = None
    error: str | None = Field(default=None, description="该用例执行失败的原因，不影响其他用例")


class EvalRunOut(BaseModel):
    run_name: str
    total: int = 0
    passed: int = 0
    hit_rate: float = Field(description="Top-K 命中率 = 通过用例 / 总用例")
    grounded_rate: float = Field(description="有依据回答比例 = 带引用回答 / 资料内用例")
    no_answer_rate: float = Field(description="无依据问题正确处理率 = 明说没资料 / 资料外用例")
    top1_rate: float | None = Field(
        default=None,
        description="首位命中率 = 排序第一命中预期文档 / 填了预期文档的用例；该批没填则为 null",
    )
    top_k: int
    min_score: float
    retrieval_mode: str | None = Field(default=None, description="本次运行的检索方式")
    expand_query: bool = False
    model: str | None = None
    took_ms: int = 0
    items: list[EvalRunItemOut] = Field(default_factory=list)


class EvalRunInfoOut(BaseModel):
    """一次运行的头信息：运行记录列表与参数对比用，不含逐条明细。"""

    run_name: str
    create_at: datetime
    total: int = 0
    passed: int = 0
    hit_rate: float = 0.0
    grounded_rate: float = 0.0
    no_answer_rate: float = 0.0
    top1_rate: float | None = None
    top_k: int = 5
    min_score: float = 0.0
    retrieval_mode: str | None = None
    expand_query: bool = False
    model: str | None = None
    avg_cost_ms: int | None = None


class EvalCompareCellOut(BaseModel):
    run_name: str
    hit_chunks: int = 0
    hit_docs: int = 0
    top1_hit: bool = False
    top1_eval: bool = False
    passed: bool = False
    insufficient: bool = False
    grounded: bool = False
    cost_ms: int | None = None


class EvalCompareRowOut(BaseModel):
    case_id: int
    question: str
    category: str | None = None
    min_chunks: int = 1
    min_docs: int = 1
    expected_doc: str | None = None
    cells: list[EvalCompareCellOut] = Field(default_factory=list)


class EvalCompareOut(BaseModel):
    runs: list[EvalRunInfoOut] = Field(default_factory=list)
    rows: list[EvalCompareRowOut] = Field(default_factory=list)


class EvalJudgeIn(BaseModel):
    manual_judge: Literal["pass", "fail"]


class EvalStatsOut(BaseModel):
    cases: int = 0
    enabled: int = 0
    runs: int = 0
    last_run_name: str | None = None
    last_run_at: datetime | None = None
    last_hit_rate: float | None = None
    last_grounded_rate: float | None = None
    last_top1_rate: float | None = None
    top_k: int = 5
    min_score: float = 0.0
    retrieval_mode: str | None = None
    model: str | None = None
