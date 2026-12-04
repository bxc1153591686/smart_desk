"""智能体执行引擎：一套工具与 trace，四种架构。

## 四种架构不是四套代码

ReAct / Plan & Execute / Router+Skill / LangGraph 的差别只在**"下一步做什么"由谁决定**：

| 架构 | 谁决定下一步 | 本文件的实现 |
| --- | --- | --- |
| ReAct | 模型每轮看完观察再决定 | `_react`：循环问模型，直到它不给 tool_calls |
| Plan & Execute | 模型先出计划，再按计划执行 | `_plan_execute`：先要一次 plan，注回消息再走 ReAct |
| Router + Skill | 模型只决定"谁来接" | `_router`：分类→置信度→委派到具体 agent |
| LangGraph | 代码固定节点顺序 | `_langgraph`：节点写死，模型只负责节点内生成 |

共用的是：工具调用（权限/参数/reason 校验在 tools.py）、trace 埋点、5 次上限、
失败老实报。这四件事如果各写一遍，迟早出现"某个 agent 忘了校验权限"。

## 为什么上限到了要"收口"而不是"直接掐断"

`agent_max_tool_calls` 到顶后，仍然发一次**不带工具**的请求让模型基于已有观察作答。
直接抛异常等于把已经查到的信息全丢掉，用户看到"运行失败"却不知道为什么；
让它收口，至少能拿到"基于已查到的 3 张单，我的判断是…，但还缺 X"。

## 失败口径

工具失败 → 观察里写"系统不可用"，模型继续（它可能换个工具）；模型失败 → 整轮
`fail`，`error_msg` 只放受控文案，不把 HTTP 响应体透给前端。
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import tools as tool_box
from app.agents.registry import AGENT_MAP, ROUTER_SKILLS, AgentSpec, get_agent
from app.agents.tracing import AgentTrace
from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.rag.llm import LlmMessage, LlmToolReply, ToolCall, get_llm

logger = logging.getLogger(__name__)

_JSON_OBJ = re.compile(r"\{.*\}", re.S)


@dataclass(slots=True)
class AgentRunResult:
    agent_id: str
    answer: str = ""
    result_status: str = "success"
    note: str | None = None
    model: str = ""
    provider: str = ""
    token_in: int = 0
    token_out: int = 0
    cost_ms: int = 0
    tool_calls: int = 0
    steps: int = 0
    plan: list[str] = field(default_factory=list)
    skill: str | None = None
    confidence: float | None = None
    drafts: list[dict[str, Any]] = field(default_factory=list)
    # 周报这类"取数 + 撰写"的智能体要把底稿一并带出来：报告正文给主管看，
    # 底稿给页面做指标卡与溯源——没有它，页面只能再算一遍，口径必然漂移。
    findings: dict[str, Any] | None = None
    trace: AgentTrace | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "answer": self.answer,
            "result_status": self.result_status,
            "note": self.note,
            "model": self.model,
            "provider": self.provider,
            "token_in": self.token_in,
            "token_out": self.token_out,
            "cost_ms": self.cost_ms,
            "tool_calls": self.tool_calls,
            "steps": self.steps,
            "plan": self.plan,
            "skill": self.skill,
            "confidence": self.confidence,
            "drafts": self.drafts,
            "findings": self.findings,
            "spans": self.trace.skeleton() if self.trace else [],
            "langsmith_run_id": self.trace.run_id if self.trace else None,
            "tracing_online": self.trace.online if self.trace else False,
        }


def _clean(text: str | None) -> str:
    """清掉模型写在开头的 `/n` 残留：qwen 偶尔用 `/n` 代替换行。

    只处理开头：正文里的 `/n` 可能是路径或命令的一部分，动了就改坏内容。
    顺带吃掉零宽字符——它会挡住 startswith，让清理看起来"没生效"。
    """
    out = (text or "").strip().lstrip("\u200b\ufeff")
    while True:
        stripped = re.sub(r"^(?:/n|\\n)+", "", out).lstrip()
        if stripped == out:
            break
        out = stripped
    return out.strip()


# 括号里带下划线英文字段名的整段注释，例如"（pending_confirm = 0）"。
# 周报是给主管看的，字段名对他没有意义；提示词已禁止，但模型不保证遵守。
_FIELD_NOTE = re.compile(r"[（(][^（）()]*\b[a-z]{2,}(?:_[a-z0-9]+)+\b[^（）()]*[)）]")


def _strip_field_names(text: str) -> str:
    """删掉正文里夹带的 JSON 字段注释，只用于周报这类"写给人看"的产出。"""
    cleaned = _FIELD_NOTE.sub("", text)
    return cleaned.replace("（）", "").replace("()", "").strip()


# "两个数字对不上但其实是口径差异"这类误报的典型措辞
_FALSE_ALARM_WORDS = ("矛盾", "不一致", "对不上", "不相等", "冲突")
# 两种口径的标志：只有"按关闭时间的闭环量"与"当前状态分布的已闭环"被同时拿来对比，
# 才算口径误报。单独出现字段名不能放行——真问题（编造数字）也可能夹带字段名。
_CLOSED_CALIBER = re.compile(r"closed|按关闭", re.I)
_STATUS_CALIBER = re.compile(r"by_status|已闭环|当前状态", re.I)


def _is_false_alarm(reason: str) -> bool:
    """判断质检原因是不是把合法的口径差异当成了问题。"""
    return bool(
        _CLOSED_CALIBER.search(reason)
        and _STATUS_CALIBER.search(reason)
        and any(w in reason for w in _FALSE_ALARM_WORDS)
    )


def _weekly_check_verdict(check_content: str | None) -> tuple[str | None, bool]:
    """把质检员的两行输出解析成 (note, passed)。

    质检员偶尔不按规范输出：写英文字段名，或把按关闭时间统计的"闭环量"与
    "按当前状态分布的已闭环"当成矛盾。两者分母本就不同，这类误报若标黄会误导主管，
    统一放行。真正用中文指出的编造 / 空话仍会落到 need_input 让人复核。
    """
    raw = (check_content or "").strip()
    if raw.upper().startswith("PASS"):
        return None, True
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    reason = lines[-1] if lines else ""
    if _is_false_alarm(reason):
        return None, True
    if not reason:
        return "自检未通过：质检员未说明原因", False
    reason = re.sub(r"\s+", " ", _strip_field_names(reason))[:160]
    return "自检未通过：" + reason, False


def _assistant_msg(reply: LlmToolReply) -> LlmMessage:
    """把模型返回的 tool_calls 原样回填：少一个 id 下一轮就会 400。"""
    return {
        "role": "assistant",
        "content": reply.content or None,
        "tool_calls": [
            {
                "id": c.id,
                "type": "function",
                "function": {
                    "name": c.name,
                    "arguments": json.dumps(c.arguments, ensure_ascii=False),
                },
            }
            for c in reply.tool_calls
        ],
    }


def _parse_json_obj(text: str) -> dict[str, Any] | None:
    """从模型输出里抠出第一个 JSON 对象：它常带 ```json 围栏或前后解释。"""
    match = _JSON_OBJ.search(text or "")
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


class _Usage:
    """token 与耗时的累加器：一次运行可能有 4~6 次模型调用，要合计。"""

    def __init__(self) -> None:
        self.token_in = 0
        self.token_out = 0
        self.model = ""
        self.provider = ""
        self.calls = 0

    def add(self, reply: LlmToolReply) -> None:
        self.token_in += reply.token_in
        self.token_out += reply.token_out
        self.model = reply.model or self.model
        self.provider = reply.provider or self.provider
        self.calls += 1


class AgentRuntime:
    def __init__(
        self, db: AsyncSession, user: CurrentUser, temperature: float | None = None
    ) -> None:
        self.db = db
        self.user = user
        # 温度只会来自编排页的覆盖配置；为空则由 llm 客户端用 .env 默认（0.2）
        self.temperature = temperature
        self.llm = get_llm()

    async def run(
        self,
        agent_id: str,
        question: str,
        *,
        model: str | None = None,
        prompt: str | None = None,
        history: list[LlmMessage] | None = None,
        days: int | None = None,
    ) -> AgentRunResult:
        spec = get_agent(agent_id)
        if spec is None:
            raise BizException(ErrorCode.PARAM_INVALID, f"未知智能体：{agent_id}", 404)

        started = time.perf_counter()
        trace = AgentTrace(agent_id=agent_id, question=question)
        result = AgentRunResult(agent_id=agent_id, trace=trace)
        usage = _Usage()
        system_prompt = prompt or spec.default_prompt

        try:
            # 这一层是"架构执行段"，不是根节点：根已经是 agent:<id>（由 AgentTrace 建），
            # 再叫一遍 agent:<id> 在 LangSmith 树里就是自己套自己。按规范用 skill:<name>
            # 表示"跑了哪种能力"，detail 里保留中文架构名。
            with trace.span(f"skill:{spec.arch}", "skill", detail=spec.arch_label):
                if spec.arch == "react":
                    out = await self._react(
                        spec, question, system_prompt, model, history, trace, usage
                    )
                elif spec.arch == "plan_execute":
                    out = await self._plan_execute(
                        spec, question, system_prompt, model, history, trace, usage
                    )
                elif spec.arch == "router":
                    out = await self._router(question, system_prompt, model, history, trace, usage)
                elif spec.arch == "langgraph":
                    # 只有周报走这条路；days 是统计窗口（其余智能体传 None 也不会用到）
                    out = await self._langgraph(
                        question, system_prompt, model, trace, usage, days=days
                    )
                else:  # rag：走既有 pipeline，保证与问答页同一套阈值与引用解析
                    out = await self._rag(question, model, history, trace, usage)
        except BizException as exc:
            trace.finish(error=exc.msg)
            result.result_status = "fail"
            result.answer = ""
            result.note = exc.msg
            result.cost_ms = int((time.perf_counter() - started) * 1000)
            result.model, result.provider = usage.model, usage.provider
            result.token_in, result.token_out = usage.token_in, usage.token_out
            result.tool_calls = trace.tool_calls
            result.steps = len(trace.spans)
            return result

        result.answer = out["answer"]
        result.result_status = out.get("status", "success")
        result.note = out.get("note")
        result.plan = out.get("plan", [])
        result.skill = out.get("skill")
        result.confidence = out.get("confidence")
        result.drafts = out.get("drafts", [])
        result.findings = out.get("findings")
        result.cost_ms = int((time.perf_counter() - started) * 1000)
        result.model = usage.model or settings.llm_model
        result.provider = usage.provider or settings.llm_provider
        result.token_in, result.token_out = usage.token_in, usage.token_out
        result.tool_calls = trace.tool_calls
        result.steps = len(trace.spans)

        trace.finish(
            outputs={
                "status": result.result_status,
                "tool_calls": result.tool_calls,
                "chars": len(result.answer),
            },
            error=result.note if result.result_status == "fail" else None,
        )
        return result

    # ---------------------------------------------------------------- ReAct
    async def _react(
        self,
        spec: AgentSpec,
        question: str,
        system_prompt: str,
        model: str | None,
        history: list[LlmMessage] | None,
        trace: AgentTrace,
        usage: _Usage,
        prefix: str = "",
    ) -> dict[str, Any]:
        messages: list[LlmMessage] = [{"role": "system", "content": system_prompt}]
        messages.extend(history or [])
        messages.append({"role": "user", "content": question})
        schemas = tool_box.schemas_for(spec.agent_id)
        drafts: list[dict[str, Any]] = []
        calls = 0
        round_no = 0

        while True:
            round_no += 1
            # 到顶后不再提供工具：让模型基于已有观察收口，而不是无视上限继续要工具
            allow_tools = calls < settings.agent_max_tool_calls
            with trace.span(f"{prefix}llm:step-{round_no}", "llm") as sp:
                reply = await self.llm.chat_with_tools(
                    messages,
                    schemas if allow_tools else [],
                    model=model,
                    temperature=self.temperature,
                )
                sp.detail = (
                    "请求工具：" + "、".join(c.name for c in reply.tool_calls)
                    if reply.tool_calls
                    else f"输出 {len(reply.content)} 字"
                )
            usage.add(reply)

            if not reply.tool_calls:
                answer = _clean(reply.content)
                if not answer:
                    return {
                        "answer": "本次运行没有产出结论：模型未返回内容。请重试或换一个模型。",
                        "status": "fail",
                        "note": "模型返回空内容",
                        "drafts": drafts,
                    }
                return {"answer": answer, "status": "success", "drafts": drafts}

            if not allow_tools:
                return {
                    "answer": (
                        f"已达到单次运行的工具调用上限（{settings.agent_max_tool_calls} 次），"
                        "为避免反复试探已停止继续查询。请缩小问题范围，或直接查看台账后再试。"
                    ),
                    "status": "need_input",
                    "note": "触发工具调用上限，未生成结论",
                    "drafts": drafts,
                }

            messages.append(_assistant_msg(reply))
            for idx, call in enumerate(reply.tool_calls):
                if idx > 0:
                    # 串行模式：多出来的调用回一条"未执行"，保证 assistant/tool 消息配平。
                    # 措辞必须同时挡住两件事：① 模型以为"它在排队、等结果"，写一句"待返回后补充"
                    # 就收尾；② 更糟的是把没执行的工具当成已查到——实测出现过凭空编出 4 条
                    # 历史工单和"张伟"的情况。所以这里明确写"没有任何结果、不得编造"。
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": (
                                "未执行：一次只执行一个工具调用，本次调用**没有任何结果**。"
                                "不要假设该工具已返回，也不得编造它的结果。"
                                "若仍需该工具，请在下一轮单独调用它；否则请基于已有结果继续。"
                            ),
                        }
                    )
                    continue
                outcome = await self._exec_tool(spec.agent_id, call, trace, prefix)
                calls += 1
                if outcome.get("draft"):
                    drafts.append(outcome["draft"])
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": outcome["observation"]}
                )

    # ---------------------------------------------------------------- Plan & Execute
    async def _plan_execute(
        self,
        spec: AgentSpec,
        question: str,
        system_prompt: str,
        model: str | None,
        history: list[LlmMessage] | None,
        trace: AgentTrace,
        usage: _Usage,
    ) -> dict[str, Any]:
        with trace.span("llm:plan", "llm") as sp:
            reply = await self.llm.chat(
                [
                    {
                        "role": "system",
                        "content": (
                            system_prompt + "\n\n先输出执行计划：3~5 步，每步一行，以序号开头。"
                            "只输出计划本身，不要解释、不要执行。"
                        ),
                    },
                    {"role": "user", "content": question},
                ],
                model=model,
                temperature=self.temperature,
            )
            sp.detail = "已生成计划"
        usage.add(_as_tool_reply(reply))

        plan = [
            ln.strip().lstrip("0123456789.、) ").strip()
            for ln in reply.content.splitlines()
            if ln.strip()
        ][:6]
        if not plan:
            return {
                "answer": "无法生成执行计划：模型未返回可用内容。请重试。",
                "status": "fail",
                "note": "计划为空",
            }

        # 计划作为消息内容注回：模型执行时看得到自己定的步骤，跨轮次不会跑偏
        plan_msg: LlmMessage = {
            "role": "system",
            "content": "你已确定的执行计划：\n"
            + "\n".join(f"{i}. {s}" for i, s in enumerate(plan, start=1))
            + "\n请按计划执行；某步无法完成时说明卡在哪，不要跳过后假装完成。",
        }
        out = await self._react(
            spec,
            question,
            system_prompt,
            model,
            [*(history or []), plan_msg],
            trace,
            usage,
            prefix="exec/",
        )
        out["plan"] = plan
        return out

    # ---------------------------------------------------------------- Router
    async def _router(
        self,
        question: str,
        system_prompt: str,
        model: str | None,
        history: list[LlmMessage] | None,
        trace: AgentTrace,
        usage: _Usage,
    ) -> dict[str, Any]:
        with trace.span("llm:route", "llm") as sp:
            reply = await self.llm.chat(
                [
                    {
                        "role": "system",
                        "content": system_prompt + "\n\n只输出一个 JSON 对象，不要任何解释："
                        '{"skill":"dispatch|kb_qa|ticket_query|weekly_report",'
                        '"confidence":0.0~1.0,"reason":"一句话"}',
                    },
                    {"role": "user", "content": question},
                ],
                model=model,
                temperature=self.temperature,
            )
            sp.detail = "意图分类完成"
        usage.add(_as_tool_reply(reply))

        data = _parse_json_obj(reply.content) or {}
        skill = str(data.get("skill") or "").strip()
        try:
            confidence = float(data.get("confidence") or 0)
        except (TypeError, ValueError):
            confidence = 0.0
        reason = str(data.get("reason") or "").strip()

        if skill not in ROUTER_SKILLS or confidence < 0.6:
            trace.add("skill:clarify", "skill", detail=f"置信度 {confidence:.2f}，转反问")
            return {
                "answer": (
                    "我需要再确认一下你的目标：是要查某张工单的处理进度、问某个操作怎么做，"
                    "还是看这一周的分派/错分统计？说一句更具体的，我再转给对应的助手。"
                ),
                "status": "need_input",
                "note": f"路由置信度不足（{confidence:.2f}）：{reason or '意图不明确'}",
                "skill": skill or None,
                "confidence": confidence,
            }

        target = ROUTER_SKILLS[skill]
        with trace.span(f"skill:{skill}", "skill", detail=reason or target) as sp:
            if target == "rag_qa":
                out = await self._rag(question, model, history, trace, usage, prefix="skill/")
            elif target == "ticket_query":
                out = await self._ledger(question, model, trace, usage)
            else:
                spec = AGENT_MAP[target]
                # 委派后按目标智能体自己的架构跑：周报是固定节点图，用 ReAct 跑会
                # 变成"模型自己决定查什么"，节点顺序与自检环节都没了
                if spec.arch == "langgraph":
                    out = await self._langgraph(question, spec.default_prompt, model, trace, usage)
                else:
                    out = await self._react(
                        spec,
                        question,
                        spec.default_prompt,
                        model,
                        history,
                        trace,
                        usage,
                        prefix="skill/",
                    )
            sp.detail = f"{reason or target}（置信度 {confidence:.2f}）"

        out["skill"] = skill
        out["confidence"] = confidence
        # 前缀只解释"转给谁"，下游反问内容照原文放后面（那是需要用户回答的东西）
        out["answer"] = f"已转给「{_SKILL_LABEL.get(skill, skill)}」。\n\n{out['answer']}"
        return out

    async def _ledger(
        self, question: str, model: str | None, trace: AgentTrace, usage: _Usage
    ) -> dict[str, Any]:
        """台账查询技能：先查一轮，再让模型用查询结果回答（不循环，避免越查越偏）。"""
        call = ToolCall(
            id="call_ledger_1", name="ticket_query", arguments={"reason": "用户询问工单台账"}
        )
        with trace.span("tool:ticket_query", "tool", inputs={"query": question[:40]}) as sp:
            result = await tool_box.call_tool(
                "ticket_query", call.arguments, agent_id="dispatch", user=self.user, db=self.db
            )
            sp.detail = result.error or f"返回 {len((result.data or {}).get('items', []))} 条"
        reply = await self.llm.chat(
            [
                {
                    "role": "system",
                    "content": "你是台账查询助手，只依据查询结果回答，数字与单号必须来自结果。",
                },
                {"role": "user", "content": f"问题：{question}\n\n查询结果：\n{result.summary}"},
            ],
            model=model,
            temperature=self.temperature,
        )
        usage.add(_as_tool_reply(reply))
        return {"answer": _clean(reply.content), "status": "success"}

    # ---------------------------------------------------------------- LangGraph
    async def _langgraph(
        self,
        question: str,
        system_prompt: str,
        model: str | None,
        trace: AgentTrace,
        usage: _Usage,
        days: int | None = None,
    ) -> dict[str, Any]:
        """固定节点：取数 → 归因统计 → 汇总 → 撰写 → 自检。节点名即步骤名。

        `days` 是统计窗口。周报页支持近 7 / 30 天，运行台试跑不传则默认 7 天。
        """
        from datetime import datetime, timedelta
        from statistics import median

        from sqlalchemy import func, select

        from app.models.faq import BizFaqCandidate, BizFaqVersion
        from app.models.ticket import BizTicket
        from app.services import ticket_rules

        days = max(1, min(int(days or 7), 90))
        now = datetime.now()
        since = now - timedelta(days=days)
        with trace.span("取数", "node") as sp:
            with trace.span("tool:builtin_stats", "tool", detail="聚合查询") as tool_sp:
                stats = await tool_box.call_tool(
                    "builtin_stats",
                    {"days": days, "reason": "周报需要先拿到总量与结构"},
                    agent_id="weekly",
                    user=self.user,
                    db=self.db,
                )
                tool_sp.detail = stats.error or "统计完成"
                tool_sp.status = "ok" if stats.ok else "error"
            alive = (BizTicket.is_deleted == 0,)
            # 归因要拿"窗口内新建"的单做规则重算：按创建时间倒序取一批，
            # 之前是裸 limit(200)，取到哪 200 条不确定，报告数字会跳。
            rows = (
                await self.db.execute(
                    select(
                        BizTicket.title,
                        BizTicket.description,
                        BizTicket.group_code,
                        BizTicket.status,
                    )
                    .where(*alive, BizTicket.create_at >= since)
                    .order_by(BizTicket.create_at.desc())
                    .limit(500)
                )
            ).all()
            # 闭环量与处理时长按 closed_at 统计：窗口内关掉的单，可能是上周创建的
            closed_rows = (
                await self.db.execute(
                    select(BizTicket.create_at, BizTicket.closed_at).where(
                        *alive, BizTicket.closed_at >= since
                    )
                )
            ).all()
            # 结构必须是"窗口内新增"的结构，不能拿全量分布冒充本周结构
            by_group_rows = (
                await self.db.execute(
                    select(BizTicket.group_code, func.count())
                    .where(*alive, BizTicket.create_at >= since)
                    .group_by(BizTicket.group_code)
                )
            ).all()
            by_status_rows = (
                await self.db.execute(
                    select(BizTicket.status, func.count())
                    .where(*alive, BizTicket.create_at >= since)
                    .group_by(BizTicket.status)
                )
            ).all()
            created = (
                await self.db.execute(
                    select(func.count())
                    .select_from(BizTicket)
                    .where(*alive, BizTicket.create_at >= since)
                )
            ).scalar_one()
            sp.detail = (
                f"窗口内新增 {len(rows)} 张（重算样本上限 500），"
                f"窗口内闭环 {len(closed_rows)} 张，统计取数 {stats.ok}"
            )

        with trace.span("归因统计", "node") as sp:
            # 错分线索：规则判定的首选组与当前组不一致（规则是公开基线，口径可解释）。
            # 必须排除"待定组"：建单时专业组本来就没定，规则推荐任何组都会"不相等"，
            # 不排除的话，未分派的单越多，"疑似错分"就越虚高。
            misrouted: dict[str, int] = {}
            misrouted_detail: list[dict[str, Any]] = []
            assigned = 0
            for title, desc, group_code, status in rows:
                if not group_code or group_code == ticket_rules.UNASSIGNED:
                    continue
                assigned += 1
                rec = ticket_rules.recommend(title, desc)
                if rec.group_code and rec.group_code != group_code and rec.confidence >= 30:
                    from_label = ticket_rules.GROUP_LABEL.get(rec.group_code, rec.group_code)
                    to_label = ticket_rules.GROUP_LABEL.get(group_code, group_code)
                    key = f"{from_label}→{to_label}"
                    misrouted[key] = misrouted.get(key, 0) + 1
                    if len(misrouted_detail) < 10:
                        # hits 在候选组上，不在 Recommendation 上：取首选组命中的词
                        top = rec.candidates[0] if rec.candidates else None
                        misrouted_detail.append(
                            {
                                "title": (title or "")[:40],
                                "from_group": from_label,
                                "to_group": to_label,
                                "keywords": top.hits[:3] if top else [],
                                "confidence": rec.confidence,
                                "status": status,
                            }
                        )
            # 待报单员验收数（状态机里没有"待复核"，pending_confirm 才是待验收）
            pending_confirm = (
                await self.db.execute(
                    select(func.count())
                    .select_from(BizTicket)
                    .where(*alive, BizTicket.status == "pending_confirm")
                )
            ).scalar_one()
            perm = (
                await self.db.execute(
                    select(func.count())
                    .select_from(BizTicket)
                    .where(*alive, BizTicket.is_permission == 1, BizTicket.create_at >= since)
                )
            ).scalar_one()
            # FAQ 回流（提示词第 3 条要求，findings 必须真给数，否则模型只能编）：
            # 本周新起草的候选数 + 本周生效的版本数。
            faq_proposed = (
                await self.db.execute(
                    select(func.count())
                    .select_from(BizFaqCandidate)
                    .where(BizFaqCandidate.create_at >= since)
                )
            ).scalar_one()
            faq_effective = (
                await self.db.execute(
                    select(func.count())
                    .select_from(BizFaqVersion)
                    .where(BizFaqVersion.effective_at >= since)
                )
            ).scalar_one()
            sp.detail = (
                f"疑似错分 {sum(misrouted.values())} 张，待验收 {pending_confirm} 张，"
                f"FAQ 候选 {faq_proposed} / 生效 {faq_effective}"
            )

        with trace.span("汇总", "node") as sp:
            from app.services.ticket_service import STATUS_LABEL

            # 处理时长只统计"窗口内关掉、且时间可倒推"的单；负值说明数据被改过，直接丢
            durations = [
                (closed - created_at).total_seconds() / 3600
                for created_at, closed in closed_rows
                if created_at and closed and closed >= created_at
            ]
            avg_hours = round(sum(durations) / len(durations), 1) if durations else 0.0
            median_hours = round(float(median(durations)), 1) if durations else 0.0
            max_hours = round(max(durations), 1) if durations else 0.0
            closed_count = len(closed_rows)
            close_rate = round(closed_count / created * 100, 1) if created else 0.0
            misrouted_total = sum(misrouted.values())
            # 分母是"窗口内已分派的单"，未分派的不进错分口径，否则数字没意义
            misrouted_rate = round(misrouted_total / assigned * 100, 1) if assigned else 0.0
            findings = {
                "window_days": days,
                "period": {"start": since.date().isoformat(), "end": now.date().isoformat()},
                "created": created,
                "closed": closed_count,
                "close_rate": close_rate,
                "duration_hours": {
                    "avg": avg_hours,
                    "median": median_hours,
                    "max": max_hours,
                },
                "pending_confirm": pending_confirm,
                "permission": {
                    "count": perm,
                    "rate": round(perm / created * 100, 1) if created else 0.0,
                },
                "by_group": {
                    ticket_rules.GROUP_LABEL.get(code or "", code or "未填"): count
                    for code, count in by_group_rows
                },
                "by_status": {
                    STATUS_LABEL.get(status, status): count for status, count in by_status_rows
                },
                "misrouted": misrouted,
                "misrouted_detail": misrouted_detail,
                "misrouted_total": misrouted_total,
                "misrouted_rate": misrouted_rate,
                "faq": {"proposed": faq_proposed, "effective": faq_effective},
                "snapshot": {"total": (stats.data or {}).get("total")},
            }
            sp.detail = (
                f"新增 {created} 张，闭环 {closed_count} 张，"
                f"疑似错分 {misrouted_total} 张（{misrouted_rate}%）"
            )

        with trace.span("撰写", "node") as sp:
            reply = await self.llm.chat(
                [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": (
                            f"问题：{question}\n\n统计窗口内数据（JSON，数字不得改动）：\n"
                            + json.dumps(findings, ensure_ascii=False)
                        ),
                    },
                ],
                model=model,
                temperature=self.temperature,
            )
            sp.detail = f"生成 {len(reply.content)} 字"
        usage.add(_as_tool_reply(reply))
        draft = _strip_field_names(_clean(reply.content))

        with trace.span("自检", "node") as sp:
            check = await self.llm.chat(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是周报质检员。检查报告里的数字是否都能在给定数据中找到、"
                            "是否出现「加强管理」这类空话、是否有编造的结论。"
                            "只回答两行：第一行 PASS 或 FAIL，第二行一句话原因（用中文，"
                            "不要出现 closed、by_status、snapshot 这类英文字段名）。\n"
                            "重要：以下两个数字不同是正常的，不是矛盾，不要据此判 FAIL——"
                            "closed 是「窗口内按关闭时间关闭的单」，by_status 里的"
                            "「已闭环」是「窗口内新建的单当前处于已闭环状态」，"
                            "两者统计口径与分母都不同；snapshot.total 是全量存量，"
                            "与窗口内新增 created 不同也不是矛盾。"
                            "只要数字能在给定数据里找到，就应判 PASS。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": "数据："
                        + json.dumps(findings, ensure_ascii=False)
                        + "\n\n报告：\n"
                        + draft,
                    },
                ],
                model=model,
                temperature=self.temperature,
            )
            sp.detail = (
                (check.content or "").splitlines()[0][:40] if check.content else "自检无输出"
            )
        usage.add(_as_tool_reply(check))

        note, passed = _weekly_check_verdict(check.content)
        return {
            "answer": draft,
            "status": "success" if passed else "need_input",
            "note": note,
            "findings": findings,
        }

    # ---------------------------------------------------------------- RAG
    async def _rag(
        self,
        question: str,
        model: str | None,
        history: list[LlmMessage] | None,
        trace: AgentTrace,
        usage: _Usage,
        prefix: str = "",
    ) -> dict[str, Any]:
        from app.rag import pipeline
        from app.services.kb_service import KbService

        with trace.span(
            f"{prefix}tool:rag_search", "tool", detail=f"top_k={settings.rag_top_k}"
        ) as sp:
            search = await KbService(self.db).search(question, settings.rag_top_k, None)
            from app.services.faq_search import merge_faq_hits, search_faq  # noqa: PLC0415

            faq_hits = await search_faq(question, self.db, settings.rag_top_k)
            if faq_hits:
                search.hits = merge_faq_hits(search.hits, faq_hits, settings.rag_top_k)
            sp.detail = (
                f"{len(search.hits)} 条命中，最高 {search.hits[0].score:.2f}"
                if search.hits
                else "无命中"
            )

        with trace.span(f"{prefix}llm:answer", "llm") as sp:
            rag = await pipeline.answer(question, search.hits, history=history, model=model)
            sp.detail = (
                "资料不足，未调模型" if rag.insufficient else f"引用 {len(rag.citations)} 条"
            )
        usage.token_in += rag.token_in
        usage.token_out += rag.token_out
        if rag.model:
            usage.model, usage.provider = rag.model, rag.provider
            usage.calls += 1

        status = "need_input" if rag.insufficient else ("success" if rag.answer else "fail")
        return {
            "answer": rag.answer,
            "status": status,
            "note": rag.note,
        }

    # ---------------------------------------------------------------- 工具执行
    async def _exec_tool(
        self, agent_id: str, call: ToolCall, trace: AgentTrace, prefix: str
    ) -> dict[str, Any]:
        safe_inputs = {k: (v[:60] if isinstance(v, str) else v) for k, v in call.arguments.items()}
        with trace.span(f"{prefix}tool:{call.name}", "tool", inputs=safe_inputs) as sp:
            result = await tool_box.call_tool(
                call.name, call.arguments, agent_id=agent_id, user=self.user, db=self.db
            )
            sp.status = "ok" if result.ok else "error"
            # 传输标在 span 上：编排页说"已拆到 MCP"和"这次真的走了 MCP"是两件事
            mark = "[MCP] " if result.transport == "mcp" else ""
            sp.detail = result.error or f"{mark}{result.summary[:56]}"

        if result.ok:
            observation = result.summary
        else:
            observation = (
                f"工具 {call.name} 调用失败：{result.error}。请换一种方式或如实说明无法完成。"
            )
        return {
            "observation": observation,
            "draft": (result.data if result.need_confirm else None),
        }


_SKILL_LABEL = {
    "dispatch": "分派助手",
    "kb_qa": "知识问答",
    "ticket_query": "台账查询",
    "weekly_report": "周报分析",
}


def _as_tool_reply(reply) -> LlmToolReply:
    """把 chat() 的 LlmReply 适配成 _Usage.add 需要的形状（无 tool_calls）。"""
    return LlmToolReply(
        content=reply.content,
        tool_calls=[],
        model=reply.model,
        provider=reply.provider,
        token_in=reply.token_in,
        token_out=reply.token_out,
        cost_ms=reply.cost_ms,
    )
