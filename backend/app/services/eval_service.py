"""问答评估服务：用例管理 + 批量运行 + 人工判定。

## 判定口径（页面上必须写清楚，否则"命中率 80%"没有意义）

| 用例类型 | 判据 | 说明 |
| --- | --- | --- |
| 资料内（min_chunks ≥ 1） | `hit_chunks ≥ min_chunks` 且 `hit_docs ≥ min_docs` | 分 ≥ 阈值 |
| 资料外（min_chunks = 0） | `insufficient = 1` 或回答无有效引用 | 明说没有，不得硬答 |

三个指标：
- **Top-K 命中率** = 通过用例 / 总用例。K 与阈值随每次运行落库，换参数后的数字不混算。
- **有依据回答比例** = 资料内用例中 `grounded=1` 的比例。它衡量"答得有没有出处"，
  与命中率不是一回事：检索到了但模型没标引用，命中率仍是 1、这里会掉。
- **无依据问题正确处理率** = 资料外用例中判通过的比例。

## 为什么串行跑

同一批 10 条用例并发打 10 个请求，最先撞上的是模型侧的限流（实测 qwen-turbo 直接 429），
拿到一半 429 的"命中率"是噪声不是结论。串行 + 每条之间 200ms 间隔，10 条约 30 秒，
在演示与验收场景里完全可接受。
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import time
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.eval import BizEvalCase, BizEvalRun
from app.rag import pipeline, rewrite
from app.repositories.eval_repo import EvalRepository
from app.schemas.eval import (
    EvalCaseIn,
    EvalCaseOut,
    EvalCompareCellOut,
    EvalCompareOut,
    EvalCompareRowOut,
    EvalJudgeIn,
    EvalRunIn,
    EvalRunInfoOut,
    EvalRunItemOut,
    EvalRunOut,
    EvalStatsOut,
)
from app.services import op_log_service
from app.services.kb_service import KbService

logger = logging.getLogger(__name__)

_THROTTLE_SECONDS = 0.2


class EvalService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = EvalRepository(db)

    # ------------------------------------------------------------------ 用例
    async def list_cases(
        self,
        *,
        offset: int,
        limit: int,
        keyword: str | None,
        category: str | None,
        enabled: int | None,
    ) -> tuple[list[EvalCaseOut], int]:
        rows, total = await self.repo.list_cases(
            offset=offset, limit=limit, keyword=keyword, category=category, enabled=enabled
        )
        latest = await self.repo.latest_runs_by_case()
        return [self._case_out(c, latest.get(c.id)) for c in rows], total

    async def create_case(self, data: EvalCaseIn, user: CurrentUser, ip: str | None) -> EvalCaseOut:
        now = datetime.now()
        case = BizEvalCase(
            question=data.question.strip(),
            expected_hit=data.expected_hit,
            expected_doc=(data.expected_doc or "").strip() or None,
            min_chunks=data.min_chunks,
            min_docs=data.min_docs if data.min_chunks else 0,
            category=data.category,
            enabled=data.enabled,
            create_at=now,
            update_at=now,
        )
        self.repo.add_case(case)
        # 先 flush 拿到 id：审计日志里的 target 要能指到具体用例，不能写 "new"
        await self.db.flush()
        await op_log_service.record(
            self.db,
            user,
            module="eval",
            action="create_case",
            target=f"case:{case.id or 'new'}",
            detail={"question": case.question[:60]},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(case)
        return self._case_out(case, None)

    async def update_case(
        self, case_id: int, data: EvalCaseIn, user: CurrentUser, ip: str | None
    ) -> EvalCaseOut:
        case = await self._require_case(case_id)
        case.question = data.question.strip()
        case.expected_hit = data.expected_hit
        case.expected_doc = (data.expected_doc or "").strip() or None
        case.min_chunks = data.min_chunks
        # 资料外用例不要求资料份数，避免"0 片段 + 1 份资料"这种自相矛盾的存法
        case.min_docs = data.min_docs if data.min_chunks else 0
        case.category = data.category
        case.enabled = data.enabled
        await op_log_service.record(
            self.db,
            user,
            module="eval",
            action="update_case",
            target=f"case:{case.id}",
            detail={"question": case.question[:60]},
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(case)
        latest = await self.repo.latest_runs_by_case()
        return self._case_out(case, latest.get(case.id))

    async def delete_case(self, case_id: int, user: CurrentUser, ip: str | None) -> None:
        case = await self._require_case(case_id)
        case.is_deleted = 1
        await op_log_service.record(
            self.db,
            user,
            module="eval",
            action="delete_case",
            target=f"case:{case.id}",
            detail={"question": case.question[:60]},
            ip=ip,
        )
        # 历史运行不删：删用例是"以后不跑了"，不是"以前没跑过"，验收要留趋势
        await self.db.commit()

    # ------------------------------------------------------------------ 运行
    async def run(self, data: EvalRunIn, user: CurrentUser, ip: str | None) -> EvalRunOut:
        cases = (
            await self.repo.cases_by_ids(data.case_ids)
            if data.case_ids is not None
            else await self.repo.enabled_cases()
        )
        if not cases:
            raise BizException(ErrorCode.EVAL_NO_CASES, "没有可运行的用例，请先启用或新增用例")

        # 运行名称必须唯一：同名两批会被 runs_by_name 汇总成一批，命中率就成了两批的平均，
        # 而用户以为是"这次的结果"。重名时自动加后缀，并在返回的 run_name 里体现。
        base_name = (data.run_name or "").strip() or f"run-{datetime.now():%m%d-%H%M%S}"
        run_name = base_name
        suffix = 1
        while await self.repo.has_run_name(run_name):
            suffix += 1
            run_name = f"{base_name}-{suffix}"
        top_k = data.top_k or settings.rag_top_k
        min_score = data.min_score if data.min_score is not None else settings.rag_min_score
        mode = data.retrieval_mode or settings.rag_mode
        expand = data.expand_query
        kb = KbService(self.db)
        started = time.perf_counter()

        for idx, case in enumerate(cases):
            if idx:
                await asyncio.sleep(_THROTTLE_SECONDS)
            row = BizEvalRun(
                case_id=case.id,
                run_name=run_name,
                hit_chunks=0,
                hit_docs=0,
                answer=None,
                citations=None,
                insufficient=0,
                grounded=0,
                top1_hit=0,
                top1_eval=1 if case.expected_doc else 0,
                top_k=top_k,
                min_score=min_score,
                retrieval_mode=mode,
                expand_query=1 if expand else 0,
                manual_judge="pending",
                cost_ms=None,
                model=None,
                created_by=user.id,
                create_at=datetime.now(),
                update_at=datetime.now(),
            )
            try:
                # 扩写在批量评估里是"同义扩写"：改写类用例靠它把召回面铺开。
                # 失败返回空列表，只影响本条的召回面，不中断整批。
                extra: list[str] = []
                if expand:
                    extra, _expand_note = await rewrite.expand_queries(case.question)
                search = await kb.search(
                    case.question, top_k, None, mode=mode, extra_queries=extra
                )
                rag = await pipeline.answer(case.question, search.hits, min_score=min_score)
                effective = [h for h in search.hits if h.score >= min_score]
                row.hit_chunks = len(effective)
                row.hit_docs = len({h.document_id for h in effective})
                # 首位命中：排序第一的片段是否来自预期文档。命中率一旦饱和（全过），
                # 这是唯一还能看出"排序变好还是变坏"的口径。
                if case.expected_doc and search.hits:
                    row.top1_hit = 1 if case.expected_doc in search.hits[0].doc_name else 0
                row.answer = rag.answer
                row.citations = [c.to_dict() for c in rag.citations] or None
                row.insufficient = 1 if rag.insufficient else 0
                row.grounded = 1 if rag.grounded else 0
                row.cost_ms = rag.cost_ms
                row.model = rag.model or None
            except Exception as exc:  # 单条失败不影响其余用例，错误原样记在这条上
                logger.warning("评估用例执行失败 case=%s err=%s", case.id, exc)
                msg = exc.msg if isinstance(exc, BizException) else str(exc)
                row.answer = f"[执行失败] {msg[:300]}"
                row.insufficient = 0
                row.grounded = 0
            self.repo.add_run(row)

        await op_log_service.record(
            self.db,
            user,
            module="eval",
            action="run",
            target=f"run:{run_name}",
            detail={
                "cases": len(cases),
                "top_k": top_k,
                "min_score": min_score,
                "mode": mode,
                "expand": expand,
            },
            ip=ip,
        )
        await self.db.commit()

        out = await self.run_detail(run_name)
        out.took_ms = int((time.perf_counter() - started) * 1000)
        return out

    async def run_detail(self, run_name: str, run_id: int | None = None) -> EvalRunOut:
        """按 run_name 汇总一次运行：落库后的唯一读数口径（返回的即库里的）。"""
        runs = await self.repo.runs_by_name(run_name)
        if not runs:
            raise BizException(ErrorCode.EVAL_RUN_FAILED, "运行记录不存在", 404)
        if run_id is not None:
            runs = [r for r in runs if r.id == run_id] or runs
        return await self._summarize(run_name, runs)

    async def list_runs(self, limit: int = 20) -> list[EvalRunInfoOut]:
        """最近的运行批次（新的在前）。参数对比页要能选"上一次"和"这一次"。

        按名称取全量行：一批 16 条就必须按 16 条汇总，不能因为分页/上限只拿到几条。
        """
        names = await self.repo.recent_run_names(limit)
        if not names:
            return []
        rows = await self.repo.runs_by_names(names)
        grouped: dict[str, list[BizEvalRun]] = {name: [] for name in names}
        for row in rows:
            grouped[row.run_name].append(row)
        grouped = {name: runs for name, runs in grouped.items() if runs}
        cases = {c.id: c for c in await self.repo.cases_by_ids(
            list({r.case_id for rows_ in grouped.values() for r in rows_})
        )}
        out: list[EvalRunInfoOut] = []
        for name, runs in grouped.items():
            summary = await self._summarize(name, runs, cases=cases)
            costs = [r.cost_ms for r in runs if r.cost_ms]
            out.append(
                EvalRunInfoOut(
                    run_name=name,
                    create_at=max(r.create_at for r in runs),
                    total=summary.total,
                    passed=summary.passed,
                    hit_rate=summary.hit_rate,
                    grounded_rate=summary.grounded_rate,
                    no_answer_rate=summary.no_answer_rate,
                    top1_rate=summary.top1_rate,
                    top_k=summary.top_k,
                    min_score=summary.min_score,
                    retrieval_mode=summary.retrieval_mode,
                    expand_query=summary.expand_query,
                    model=summary.model,
                    avg_cost_ms=int(sum(costs) / len(costs)) if costs else None,
                )
            )
        return out

    async def compare(self, names: list[str]) -> EvalCompareOut:
        """两批（或多批）运行逐条对比。

        对比的价值在"同一条用例换了参数之后变好了还是变坏了"，所以按 case_id 对齐，
        而不是按两边的顺序：两批用例集合可能不同（中途增删用例），缺的那格留空。
        """
        uniq = list(dict.fromkeys(n for n in names if n))
        if len(uniq) < 2:
            raise BizException(ErrorCode.PARAM_INVALID, "至少选择两次运行才能对比", 400)

        runs_map: dict[str, list[BizEvalRun]] = {}
        for name in uniq:
            runs = await self.repo.runs_by_name(name)
            if not runs:
                raise BizException(ErrorCode.EVAL_RUN_FAILED, f"运行记录不存在：{name}", 404)
            runs_map[name] = runs

        case_ids = list({r.case_id for rows in runs_map.values() for r in rows})
        cases = {c.id: c for c in await self.repo.cases_by_ids(case_ids)}
        infos = [await self._summarize(name, runs_map[name], cases=cases) for name in uniq]

        ordered_cases = sorted(cases.values(), key=lambda c: c.id)
        rows: list[EvalCompareRowOut] = []
        for case in ordered_cases:
            cells: list[EvalCompareCellOut] = []
            for name in uniq:
                run = next((r for r in runs_map[name] if r.case_id == case.id), None)
                if run is None:
                    continue  # 这一批没跑这条用例：留空，不补 0（0 会被读成"完全没命中"）
                cells.append(
                    EvalCompareCellOut(
                        run_name=name,
                        hit_chunks=run.hit_chunks,
                        hit_docs=run.hit_docs,
                        top1_hit=bool(run.top1_hit),
                        top1_eval=bool(run.top1_eval),
                        passed=self._passed(case, run),
                        insufficient=bool(run.insufficient),
                        grounded=bool(run.grounded),
                        cost_ms=run.cost_ms,
                    )
                )
            rows.append(
                EvalCompareRowOut(
                    case_id=case.id,
                    question=case.question,
                    category=case.category,
                    min_chunks=case.min_chunks,
                    min_docs=case.min_docs,
                    expected_doc=case.expected_doc,
                    cells=cells,
                )
            )

        return EvalCompareOut(
            runs=[
                EvalRunInfoOut(
                    run_name=info.run_name,
                    create_at=max(r.create_at for r in runs_map[info.run_name]),
                    total=info.total,
                    passed=info.passed,
                    hit_rate=info.hit_rate,
                    grounded_rate=info.grounded_rate,
                    no_answer_rate=info.no_answer_rate,
                    top1_rate=info.top1_rate,
                    top_k=info.top_k,
                    min_score=info.min_score,
                    retrieval_mode=info.retrieval_mode,
                    expand_query=info.expand_query,
                    model=info.model,
                )
                for info in infos
            ],
            rows=rows,
        )

    async def judge(self, run_id: int, data: EvalJudgeIn, user: CurrentUser) -> EvalRunOut:
        run = await self.repo.get_run(run_id)
        if run is None:
            raise BizException(ErrorCode.EVAL_RUN_FAILED, "运行记录不存在", 404)
        run.manual_judge = data.manual_judge
        await self.db.commit()
        return await self.run_detail(run.run_name, run_id=None)

    # ------------------------------------------------------------------ 统计
    async def stats(self) -> EvalStatsOut:
        last_name = await self.repo.latest_run_name()
        out = EvalStatsOut(
            cases=await self.repo.count_cases(),
            enabled=await self.repo.count_cases(enabled_only=True),
            runs=await self.repo.count_runs(),
            top_k=settings.rag_top_k,
            min_score=settings.rag_min_score,
            retrieval_mode=settings.rag_mode,
            model=settings.llm_model,
        )
        if last_name:
            runs = await self.repo.runs_by_name(last_name)
            summary = await self._summarize(last_name, runs)
            out.last_run_name = last_name
            out.last_run_at = max((r.create_at for r in runs), default=None)
            out.last_hit_rate = summary.hit_rate
            out.last_grounded_rate = summary.grounded_rate
            out.last_top1_rate = summary.top1_rate
        return out

    async def export_csv(self, run_name: str) -> str:
        """导出一次运行的结果：一行一条用例，运行口径随行落，脱离系统也能解释数字。

        用 BOM 头（utf-8-sig）而不是裸 utf-8：Excel 双击中文才不乱码。
        单元格以 = + - @ 开头时前置单引号，避免被 Excel 当公式执行（CSV 注入）。
        """
        out = await self.run_detail(run_name)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "运行名称",
                "导出时间",
                "用例ID",
                "类别",
                "问题",
                "预期检索",
                "最低片段",
                "最低资料",
                "命中片段",
                "命中资料",
                "首位命中",
                "首位已测",
                "自动判定",
                "资料不足",
                "有依据",
                "人工判定",
                "回答",
                "错误信息",
                "引用编号",
                "耗时(ms)",
                "模型",
                "检索方式",
                "K",
                "阈值",
                "同义扩写",
            ]
        )
        exported_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for item in out.items:
            nos = ",".join(
                str(c.get("no")) for c in (item.citations or []) if isinstance(c, dict)
            )
            row = (
                out.run_name,
                exported_at,
                item.case_id,
                item.category,
                item.question,
                item.expected_hit,
                item.min_chunks,
                item.min_docs,
                item.hit_chunks,
                item.hit_docs,
                "是" if item.top1_hit else "否",
                "是" if item.top1_eval else "否",
                "通过" if item.passed else "不通过",
                "是" if item.insufficient else "否",
                "是" if item.grounded else "否",
                item.manual_judge,
                item.answer,
                item.error,
                nos,
                item.cost_ms,
                item.model,
                out.retrieval_mode,
                out.top_k,
                out.min_score,
                "是" if out.expand_query else "否",
            )
            writer.writerow([self._csv_cell(v) for v in row])
        return "\ufeff" + buf.getvalue()

    @staticmethod
    def _csv_cell(value: object) -> str:
        text = "" if value is None else str(value)
        return "'" + text if text.startswith(("=", "+", "-", "@")) else text

    # ------------------------------------------------------------------ 内部
    async def _summarize(
        self,
        run_name: str,
        runs: list[BizEvalRun],
        *,
        cases: dict[int, BizEvalCase] | None = None,
    ) -> EvalRunOut:
        if cases is None:
            cases = {c.id: c for c in await self.repo.cases_by_ids([r.case_id for r in runs])}
        items: list[EvalRunItemOut] = []
        passed = 0
        inside_total = inside_grounded = 0
        outside_total = outside_passed = 0
        top1_total = top1_hit = 0

        for r in runs:
            case = cases.get(r.case_id)
            if case is None:
                continue
            ok = self._passed(case, r)
            passed += 1 if ok else 0
            if case.min_chunks > 0:
                inside_total += 1
                inside_grounded += 1 if r.grounded else 0
                # 只统计"这次真的算了首位命中"的行：用例后来补了预期文档，不能让历史批次
                # 突然多出一个 0%（那是"没测"，不是"全没排对"）
                if r.top1_eval:
                    top1_total += 1
                    top1_hit += 1 if r.top1_hit else 0
            else:
                outside_total += 1
                outside_passed += 1 if ok else 0
            items.append(
                EvalRunItemOut(
                    run_id=r.id,
                    case_id=r.case_id,
                    question=case.question,
                    category=case.category,
                    expected_hit=case.expected_hit,
                    min_chunks=case.min_chunks,
                    min_docs=case.min_docs,
                    hit_chunks=r.hit_chunks,
                    hit_docs=r.hit_docs,
                    top1_hit=bool(r.top1_hit),
                    top1_eval=bool(r.top1_eval),
                    passed=ok,
                    insufficient=bool(r.insufficient),
                    grounded=bool(r.grounded),
                    answer=r.answer,
                    citations=r.citations,
                    manual_judge=r.manual_judge,
                    cost_ms=r.cost_ms,
                    model=r.model,
                    error=r.answer[len("[执行失败] ") : 300]
                    if (r.answer or "").startswith("[执行失败]")
                    else None,
                )
            )

        total = len(items)
        first = runs[0] if runs else None
        return EvalRunOut(
            run_name=run_name,
            total=total,
            passed=passed,
            hit_rate=round(passed / total, 4) if total else 0.0,
            grounded_rate=round(inside_grounded / inside_total, 4) if inside_total else 0.0,
            no_answer_rate=round(outside_passed / outside_total, 4) if outside_total else 0.0,
            # 没有可统计的用例时给 None（页面显示"—"），不给 0：0% 会被读成"一条都没排对"
            top1_rate=round(top1_hit / top1_total, 4) if top1_total else None,
            top_k=(first.top_k if first and first.top_k else settings.rag_top_k),
            min_score=(
                float(first.min_score)
                if first is not None and first.min_score is not None
                else settings.rag_min_score
            ),
            model=next((r.model for r in runs if r.model), None),
            retrieval_mode=first.retrieval_mode if first else None,
            expand_query=bool(first.expand_query) if first else False,
            items=items,
        )

    @staticmethod
    def _passed(case: BizEvalCase, run: BizEvalRun) -> bool:
        # 执行失败（模型 429/超时/检索异常）不是模型"正确回答了资料外问题"，
        # 不能靠 grounded=0 混进通过数，否则命中率虚高、失败被当成功。
        if run.answer and str(run.answer).startswith("[执行失败]"):
            return False
        if case.min_chunks <= 0:
            # 资料外：明说没资料才算对；硬答一段哪怕有引用，也是伪造出处
            return bool(run.insufficient) or not run.grounded
        return run.hit_chunks >= case.min_chunks and run.hit_docs >= case.min_docs

    async def _require_case(self, case_id: int) -> BizEvalCase:
        case = await self.repo.get_case(case_id)
        if case is None:
            raise BizException(ErrorCode.EVAL_CASE_NOT_FOUND, "用例不存在或已删除", 404)
        return case

    @staticmethod
    def _case_out(case: BizEvalCase, run: BizEvalRun | None) -> EvalCaseOut:
        return EvalCaseOut(
            id=case.id,
            question=case.question,
            expected_hit=case.expected_hit,
            expected_doc=case.expected_doc,
            min_chunks=case.min_chunks,
            min_docs=case.min_docs,
            category=case.category,
            enabled=case.enabled,
            create_at=case.create_at,
            last_hit_chunks=run.hit_chunks if run else None,
            last_hit_docs=run.hit_docs if run else None,
            last_manual_judge=run.manual_judge if run else None,
            last_run_at=run.create_at if run else None,
        )
