"""智能体编排与运行台服务。

## 一次运行的落库口径

`ai_exec_record` 一条：模型、耗时、工具次数、步数、结果状态、`langsmith_run_id`、
span 骨架。**不写 ai_chat_message**：运行台的试跑是"验证智能体会不会用工具"，
不是用户的正式会话；把它写进会话列表会让问答页多出一堆测试对话。

需要带上下文时用 `session_id` 注入历史（只读），但不往会话里追加消息。

## 停用即不可运行

`ai_agent_config.enabled=0` 时 run 直接 400，而不是"停用了但还能跑"——停用的语义
是"这一版提示词有问题，先别用"，能跑就等于没停。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import tools as tool_box
from app.agents.registry import AGENT_MAP, AGENTS, AgentSpec
from app.agents.runtime import AgentRuntime
from app.agents.tracing import trace_url
from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.agent_config import AiAgentConfig
from app.models.chat import AiExecRecord
from app.models.model_config import AiModelConfig
from app.rag import memory
from app.repositories.chat_repo import ChatRepository
from app.schemas.agent import (
    AgentOut,
    AgentRunIn,
    AgentRunOut,
    AgentRunStatsOut,
    AgentUpdateIn,
    ExecRecordDetailOut,
    ExecRecordOut,
)
from app.services import op_log_service

# 运行台列表最多回看 90 天：更早的记录留着审计，但不必出现在默认列表里
_LIST_DAYS = 90


class AgentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ------------------------------------------------------------------ 编排
    async def list_agents(self) -> list[AgentOut]:
        configs = await self._configs()
        return [self._merge(spec, configs.get(spec.agent_id)) for spec in AGENTS]

    async def get_agent(self, agent_id: str) -> AgentOut:
        spec = self._require_spec(agent_id)
        configs = await self._configs()
        return self._merge(spec, configs.get(agent_id))

    async def update(
        self, agent_id: str, data: AgentUpdateIn, user: CurrentUser, ip: str | None
    ) -> AgentOut:
        spec = self._require_spec(agent_id)
        row = await self._config(agent_id)
        if row is None:
            row = AiAgentConfig(
                agent_id=agent_id,
                enabled=1,
                create_at=datetime.now(),
                update_at=datetime.now(),
            )
            self.db.add(row)

        if data.enabled is not None:
            row.enabled = data.enabled
        if data.reset_overrides:
            row.system_prompt = None
            row.model = None
            row.temperature = None
        else:
            if data.reset_prompt:
                row.system_prompt = None
            elif data.system_prompt is not None:
                text = data.system_prompt.strip()
                row.system_prompt = text or None
            if data.model is not None:
                row.model = data.model.strip() or None
            if data.temperature is not None:
                row.temperature = data.temperature
        row.updated_by = user.id
        row.update_at = datetime.now()

        await op_log_service.record(
            self.db,
            user,
            module="agent",
            action="update",
            target=f"agent:{agent_id}",
            detail={
                "enabled": row.enabled,
                "prompt_overridden": bool(row.system_prompt),
                "model": row.model,
            },
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(row)
        return self._merge(spec, row)

    # ------------------------------------------------------------------ 运行
    async def run(
        self, agent_id: str, data: AgentRunIn, user: CurrentUser, ip: str | None
    ) -> AgentRunOut:
        spec = self._require_spec(agent_id)
        config = await self._config(agent_id)
        if config is not None and config.enabled != 1:
            raise BizException(
                ErrorCode.AGENT_DISABLED, f"智能体「{spec.name}」已停用，先在编排页启用", 400
            )
        # 试跑页只让选、不让填，但 API 直调仍可能塞无效模型名。这里兜一道白名单：
        # 留空表示用智能体/环境默认（历史配置可能不在清单里，不能误伤），只有显式
        # 传入的模型才校验——允许集合与 /chat/models 同源，避免两处口径漂移。
        if data.model:
            await self._ensure_model_allowed(data.model)

        history = None
        if data.session_id:
            history = await self._history(data.session_id, user)

        runtime = AgentRuntime(self.db, user, temperature=(config.temperature if config else None))
        result = await runtime.run(
            agent_id,
            data.question.strip(),
            model=(data.model or (config.model if config else None)),
            prompt=(config.system_prompt if config else None),
            history=history,
            days=data.days,
        )

        rec = AiExecRecord(
            agent_id=agent_id,
            session_id=data.session_id,
            message_id=None,
            model=result.model,
            provider=result.provider,
            query=data.question.strip()[:500],
            cost_ms=result.cost_ms,
            tool_calls=result.tool_calls,
            steps=result.steps,
            result_status=result.result_status,
            langsmith_run_id=result.trace.run_id if result.trace else None,
            trace_spans=result.trace.skeleton() if result.trace else None,
            error_msg=(result.note or "")[:500] or None,
            create_at=datetime.now(),
        )
        self.db.add(rec)
        # 执行记录与审计必须同事务：先 flush 拿到 rec.id 供审计明细引用，
        # 最后只 commit 一次。此前两次 commit 会出现"执行记录成功、审计丢失"。
        await self.db.flush()
        await op_log_service.record(
            self.db,
            user,
            module="agent",
            action="run",
            target=f"agent:{agent_id}",
            detail={
                "exec_id": rec.id,
                "tool_calls": result.tool_calls,
                "status": result.result_status,
            },
            ip=ip,
        )
        await self.db.commit()
        await self.db.refresh(rec)

        return AgentRunOut(
            agent_id=agent_id,
            agent_name=spec.name,
            answer=result.answer,
            result_status=result.result_status,
            note=result.note,
            model=result.model,
            provider=result.provider,
            token_in=result.token_in,
            token_out=result.token_out,
            cost_ms=result.cost_ms,
            tool_calls=result.tool_calls,
            steps=result.steps,
            plan=result.plan,
            skill=result.skill,
            confidence=result.confidence,
            drafts=result.drafts,
            findings=result.findings,
            spans=result.trace.skeleton() if result.trace else [],
            exec_id=rec.id,
            langsmith_run_id=rec.langsmith_run_id,
            trace_url=trace_url(rec.langsmith_run_id),
            tracing_online=bool(result.trace and result.trace.online),
        )

    # ------------------------------------------------------------------ 运行台
    async def exec_records(
        self,
        *,
        offset: int,
        limit: int,
        agent_id: str | None = None,
        result_status: str | None = None,
    ) -> tuple[list[ExecRecordOut], int]:
        conds = [AiExecRecord.create_at >= datetime.now() - timedelta(days=_LIST_DAYS)]
        if agent_id:
            conds.append(AiExecRecord.agent_id == agent_id)
        if result_status:
            conds.append(AiExecRecord.result_status == result_status)

        total = (
            await self.db.execute(select(func.count()).select_from(AiExecRecord).where(*conds))
        ).scalar_one()
        rows = (
            await self.db.scalars(
                select(AiExecRecord)
                .where(*conds)
                .order_by(AiExecRecord.id.desc())
                .offset(offset)
                .limit(limit)
            )
        ).all()
        return [self._exec_out(r) for r in rows], total

    async def exec_detail(self, exec_id: int) -> ExecRecordDetailOut:
        row = await self.db.get(AiExecRecord, exec_id)
        if row is None:
            raise BizException(ErrorCode.PARAM_INVALID, "执行记录不存在", 404)
        base = self._exec_out(row)
        return ExecRecordDetailOut(
            **base.model_dump(),
            session_id=row.session_id,
            message_id=row.message_id,
            trace_spans=row.trace_spans or [],
            tracing_online=bool(row.langsmith_run_id),
        )

    async def stats(self) -> AgentRunStatsOut:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        rows = (
            await self.db.execute(
                select(
                    func.count(),
                    func.sum(case((AiExecRecord.result_status == "success", 1), else_=0)),
                    func.sum(case((AiExecRecord.result_status == "fail", 1), else_=0)),
                    func.sum(case((AiExecRecord.result_status == "need_input", 1), else_=0)),
                    func.avg(AiExecRecord.cost_ms),
                    func.sum(AiExecRecord.tool_calls),
                ).where(AiExecRecord.create_at >= today)
            )
        ).first()
        total = int(rows[0] or 0) if rows else 0
        success = int(rows[1] or 0) if rows else 0
        return AgentRunStatsOut(
            today_runs=total,
            success_rate=round(success / total, 4) if total else 0.0,
            avg_cost_ms=int(rows[4] or 0) if rows else 0,
            total_tool_calls=int(rows[5] or 0) if rows else 0,
            # need_input 是"信息不足主动反问"，属于正确行为，不能算进失败
            fail_count=int(rows[2] or 0) if rows else 0,
            need_input_count=int(rows[3] or 0) if rows else 0,
        )

    # ------------------------------------------------------------------ 内部
    async def _ensure_model_allowed(self, model: str) -> None:
        """显式传入的模型必须在可用清单里，否则立即 400，别等到调用模型才失败。

        允许集合与 ChatService.models() 保持一致：启用的模型服务配置 + .env 默认模型
        （没配过模型服务时清单接口就回退到它）。这样下拉里能选的一定能通过校验。
        """
        names = (
            await self.db.scalars(
                select(AiModelConfig.model_name).where(
                    AiModelConfig.enabled == 1, AiModelConfig.is_deleted == 0
                )
            )
        ).all()
        allowed = set(names) | {settings.llm_model}
        if model not in allowed:
            raise BizException(
                ErrorCode.PARAM_INVALID,
                f"模型「{model}」不在可用清单中，请从下拉选择或留空使用默认模型",
                400,
            )

    async def _configs(self) -> dict[str, AiAgentConfig]:
        rows = (
            await self.db.scalars(select(AiAgentConfig).where(AiAgentConfig.is_deleted == 0))
        ).all()
        return {r.agent_id: r for r in rows}

    async def _config(self, agent_id: str) -> AiAgentConfig | None:
        return (
            await self.db.scalars(
                select(AiAgentConfig).where(
                    AiAgentConfig.agent_id == agent_id, AiAgentConfig.is_deleted == 0
                )
            )
        ).first()

    async def _history(self, session_id: int, user: CurrentUser):
        """只读注入：会话必须属于本人，否则等于让 A 用 B 的上下文跑智能体。

        记忆口径与知识问答一致（见 app/rag/memory.py）：会话内持续记忆，开新会话清零。
        """
        session = await ChatRepository(self.db).get_session(session_id, user.id)
        if session is None:
            raise BizException(ErrorCode.CHAT_SESSION_NOT_FOUND, "会话不存在或已删除", 404)
        rows = await ChatRepository(self.db).all_messages(session_id)
        kept, _ = memory.build(
            rows, max_chars=settings.memory_max_chars, max_turns=settings.memory_turns
        )
        return kept

    @staticmethod
    def _require_spec(agent_id: str) -> AgentSpec:
        spec = AGENT_MAP.get(agent_id)
        if spec is None:
            raise BizException(ErrorCode.AGENT_NOT_FOUND, f"未知智能体：{agent_id}", 404)
        return spec

    @staticmethod
    def _merge(spec: AgentSpec, config: AiAgentConfig | None) -> AgentOut:
        overridden = bool(config and config.system_prompt)
        return AgentOut(
            agent_id=spec.agent_id,
            name=spec.name,
            arch=spec.arch,
            arch_label=spec.arch_label,
            goal=spec.goal,
            scenario=spec.scenario,
            tools=[tool_box.TOOLS[n].to_dict() for n in spec.tools if n in tool_box.TOOLS],
            skills=list(spec.skills),
            confirm_points=list(spec.confirm_points),
            flow=list(spec.flow),
            enabled=config.enabled if config else 1,
            system_prompt=(config.system_prompt if overridden else spec.default_prompt) or "",
            prompt_is_default=not overridden,
            model=config.model if config else None,
            temperature=config.temperature if config else None,
            updated_by=config.updated_by if config else None,
            update_at=config.update_at if config else None,
        )

    @staticmethod
    def _exec_out(r: AiExecRecord) -> ExecRecordOut:
        spec = AGENT_MAP.get(r.agent_id)
        return ExecRecordOut(
            id=r.id,
            agent_id=r.agent_id,
            agent_name=spec.name if spec else r.agent_id,
            model=r.model,
            provider=r.provider,
            query=r.query,
            cost_ms=r.cost_ms,
            tool_calls=r.tool_calls,
            steps=r.steps,
            result_status=r.result_status,
            langsmith_run_id=r.langsmith_run_id,
            trace_url=trace_url(r.langsmith_run_id),
            error_msg=r.error_msg,
            create_at=r.create_at,
        )
