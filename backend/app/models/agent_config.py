"""智能体运营配置（ai_agent_config）：只放"能改的东西"。

架构、工具、确认点、流程图都在 `app/agents/registry.py`——那是设计事实，改它等于改代码。
这张表只放三件运营会调的事：启停、提示词覆盖、模型/温度覆盖。空值表示"用代码默认"。

## 为什么不把默认提示词也搬进库

搬进去就有两份副本，代码改了库不改，页面上显示的提示词与真正生效的可能不一致。
现在的口径很干脆：库里有值 → 用库；没有 → 用代码里的默认（页面照实显示"默认"）。
"""

from sqlalchemy import BigInteger, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class AiAgentConfig(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "ai_agent_config"

    agent_id: Mapped[str] = mapped_column(
        String(32), unique=True, comment="与 registry.AGENTS 的 agent_id 一致"
    )
    enabled: Mapped[int] = mapped_column(
        SmallInteger, default=1, server_default="1", comment="1 启用；0 停用（运行台不可选）"
    )
    system_prompt: Mapped[str | None] = mapped_column(
        Text, comment="提示词覆盖；为空则用 registry 里的默认提示词"
    )
    model: Mapped[str | None] = mapped_column(String(64), comment="模型覆盖；为空则用全局默认")
    temperature: Mapped[float | None] = mapped_column(comment="温度覆盖；为空则用 .env 默认 0.2")
    updated_by: Mapped[int | None] = mapped_column(BigInteger, comment="最后修改人")
