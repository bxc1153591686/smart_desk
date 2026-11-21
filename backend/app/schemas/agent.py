"""智能体平台出入参：模型服务、智能体编排、运行台。

口径：
- 模型服务**不回显密钥**，只给 `api_key_ready`（环境变量里有没有值）；
- 智能体出参同时给"生效值"与"是否默认"：`system_prompt` 与 `prompt_is_default`，
  页面因此能照实显示「默认」标签，而不是把代码里的默认值当成"用户配过的"；
- 执行记录列表只给摘要，详情才带 span 骨架——列表一页 20 条，每个都带十几个 span 会很胖。
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Provider = Literal["ollama", "dashscope", "deepseek"]


# ---------------------------------------------------------------- 模型服务
class ModelIn(BaseModel):
    provider: Provider = "dashscope"
    model_name: str = Field(min_length=2, max_length=64, description="调用名，如 qwen-plus")
    display_name: str = Field(min_length=1, max_length=64, description="选择器展示名")
    base_url: str | None = Field(default=None, max_length=200)
    api_key_env: str | None = Field(
        default=None, max_length=64, description="密钥所在环境变量名，不存密钥本体"
    )
    is_default: int = Field(default=0, ge=0, le=1)
    enabled: int = Field(default=1, ge=0, le=1)
    extra: dict[str, Any] | None = None


class ModelOut(BaseModel):
    id: int
    provider: str
    model_name: str
    display_name: str
    base_url: str | None
    api_key_env: str | None
    api_key_ready: bool = Field(description="环境变量里是否已配置值（不返回密钥本体）")
    is_default: int
    enabled: int
    extra: dict[str, Any] | None
    create_at: datetime


class ModelTestOut(BaseModel):
    ok: bool
    provider: str
    model_name: str
    cost_ms: int
    message: str


# ---------------------------------------------------------------- 智能体编排
class AgentToolOut(BaseModel):
    name: str
    label: str
    permission: str
    readonly: bool
    deploy: str
    deploy_label: str
    description: str
    params: list[dict[str, Any]]


class AgentOut(BaseModel):
    agent_id: str
    name: str
    arch: str
    arch_label: str
    goal: str
    scenario: str
    tools: list[AgentToolOut]
    skills: list[str]
    confirm_points: list[str]
    flow: list[str]
    enabled: int
    system_prompt: str = Field(description="当前生效提示词（库里没配就是代码默认）")
    prompt_is_default: bool = Field(description="true 表示用的是代码里的默认提示词")
    model: str | None
    temperature: float | None
    updated_by: int | None = None
    update_at: datetime | None = None


class AgentUpdateIn(BaseModel):
    enabled: int | None = Field(default=None, ge=0, le=1)
    system_prompt: str | None = Field(default=None, max_length=4000)
    model: str | None = Field(default=None, max_length=64)
    temperature: float | None = Field(default=None, ge=0, le=1)
    reset_prompt: bool = Field(default=False, description="true 则清空提示词，回到代码默认")
    reset_overrides: bool = Field(
        default=False,
        description="true 则清空提示词/模型/温度三项覆盖，完全回到代码默认",
    )


# ---------------------------------------------------------------- 运行
class AgentRunIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    model: str | None = Field(default=None, max_length=64)
    session_id: int | None = Field(default=None, description="带会话则注入该会话最近几轮")
    days: int | None = Field(
        default=None,
        ge=1,
        le=90,
        description="统计窗口（仅周报分析使用）；留空按 7 天",
    )


class AgentDraftOut(BaseModel):
    title: str
    content: str
    source_event_ids: list[int] = []
    confirm_hint: str
    need_confirm: bool = True


class AgentRunOut(BaseModel):
    agent_id: str
    agent_name: str
    answer: str
    result_status: str
    note: str | None
    model: str
    provider: str
    token_in: int
    token_out: int
    cost_ms: int
    tool_calls: int
    steps: int
    plan: list[str] = []
    skill: str | None = None
    confidence: float | None = None
    drafts: list[dict[str, Any]] = []
    findings: dict[str, Any] | None = Field(
        default=None, description="数据底稿（周报分析返回指标明细，其余智能体为空）"
    )
    spans: list[dict[str, Any]] = []
    exec_id: int | None = None
    langsmith_run_id: str | None = None
    trace_url: str | None = None
    tracing_online: bool = False


# ---------------------------------------------------------------- 运行台
class ExecRecordOut(BaseModel):
    id: int
    agent_id: str
    agent_name: str
    model: str | None
    provider: str | None
    query: str | None
    cost_ms: int | None
    tool_calls: int
    steps: int
    result_status: str
    langsmith_run_id: str | None
    trace_url: str | None
    error_msg: str | None
    create_at: datetime


class ExecRecordDetailOut(ExecRecordOut):
    session_id: int | None
    message_id: int | None
    trace_spans: list[dict[str, Any]] = []
    tracing_online: bool = False


class AgentRunStatsOut(BaseModel):
    today_runs: int
    success_rate: float
    avg_cost_ms: int
    total_tool_calls: int
    fail_count: int = Field(description="结果状态为 fail 的次数（不含 need_input）")
    need_input_count: int = Field(default=0, description="信息不足反问的次数：不是失败")
