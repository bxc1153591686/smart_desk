"""会话与执行记录（ai_chat_session / ai_chat_message / ai_exec_record）。

会话记忆的实现口径（01 §3.11）：同一 session_id 持续注入历史，新建会话清零。
- ai_chat_session 存会话元信息与最近活跃时间；last_message_at 用于列表排序。
- ai_chat_message 存逐条消息，role 区分 user / assistant / tool / system；
  tool 消息带 tool_name 与参数摘要，供"依据出处"展示。
- ai_exec_record 存一次 Agent 运行的摘要；**决策步骤不在本地**，只在 LangSmith trace，
  这里仅存 langsmith_run_id 供运行台跳转（用户已决议：不做本地步骤表）。
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Index,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, PkMixin, SoftDeleteMixin, TimestampMixin


class AiChatSession(Base, PkMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "ai_chat_session"

    user_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="会话归属用户")
    title: Mapped[str | None] = mapped_column(String(100), comment="会话标题（首句截取）")
    agent_id: Mapped[str | None] = mapped_column(
        String(32), comment="最近使用的智能体，router 表示总入口"
    )
    model: Mapped[str | None] = mapped_column(String(64), comment="最近使用的模型")
    message_count: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="消息数，列表页展示"
    )
    last_message_at: Mapped[datetime | None] = mapped_column(
        DateTime, index=True, comment="最后消息时间，列表倒序用"
    )


class AiChatMessage(Base, PkMixin):
    __tablename__ = "ai_chat_message"

    # session_id 不单独建索引：下面的 (session_id, create_at) 复合索引已能覆盖前缀查询
    session_id: Mapped[int] = mapped_column(BigInteger, comment="会话 id")
    role: Mapped[str] = mapped_column(String(16), comment="user / assistant / tool / system")
    content: Mapped[str | None] = mapped_column(Text, comment="消息正文")
    tool_name: Mapped[str | None] = mapped_column(String(64), comment="role=tool 时的工具名")
    tool_args: Mapped[dict | None] = mapped_column(JSON, comment="工具入参摘要（不含敏感值）")
    citations: Mapped[list | None] = mapped_column(JSON, comment="引用出处：文档/片段/分数")
    exec_id: Mapped[int | None] = mapped_column(BigInteger, comment="关联执行记录 id")
    token_in: Mapped[int | None] = mapped_column(comment="输入 token")
    token_out: Mapped[int | None] = mapped_column(comment="输出 token")
    create_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="创建时间（消息只增不改）"
    )

    __table_args__ = (Index("ix_ai_chat_message_session_time", "session_id", "create_at"),)


class AiExecRecord(Base, PkMixin):
    __tablename__ = "ai_exec_record"

    # agent_id 同理：由 (agent_id, create_at) 复合索引覆盖
    agent_id: Mapped[str] = mapped_column(String(32), comment="智能体标识")
    session_id: Mapped[int | None] = mapped_column(BigInteger, index=True, comment="会话 id")
    message_id: Mapped[int | None] = mapped_column(BigInteger, comment="对应回答消息 id")
    model: Mapped[str | None] = mapped_column(String(64), comment="实际调用的模型")
    provider: Mapped[str | None] = mapped_column(
        String(20), comment="ollama / dashscope / deepseek"
    )
    query: Mapped[str | None] = mapped_column(String(500), comment="本次输入摘要")
    cost_ms: Mapped[int | None] = mapped_column(comment="总耗时毫秒")
    tool_calls: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="工具调用次数（上限 5）"
    )
    steps: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="推理步数"
    )
    result_status: Mapped[str] = mapped_column(
        String(20),
        default="success",
        server_default="success",
        comment="success / fail / need_input（信息不足反问）",
    )
    langsmith_run_id: Mapped[str | None] = mapped_column(
        String(64), comment="LangSmith run id，在线时回写；离线为 null"
    )
    trace_spans: Mapped[list | None] = mapped_column(
        JSON,
        comment="span 骨架：名称/类型/耗时/状态，不含 prompt 与入参出参（决策内容只在 LangSmith）",
    )
    error_msg: Mapped[str | None] = mapped_column(String(500), comment="失败原因（只存受控文案）")
    create_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="创建时间（只增不改）"
    )

    __table_args__ = (Index("ix_ai_exec_record_agent_time", "agent_id", "create_at"),)
