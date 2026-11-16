"""问答会话出入参。"""

from datetime import datetime

from pydantic import BaseModel, Field


class ChatSessionOut(BaseModel):
    id: int
    title: str | None = None
    agent_id: str | None = None
    model: str | None = None
    message_count: int = 0
    last_message_at: datetime | None = None
    create_at: datetime


class ChatSessionIn(BaseModel):
    title: str | None = Field(default=None, max_length=100, description="不传则取首问前 30 字")


class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str | None = None
    citations: list[dict] | None = Field(default=None, description="引用：编号/出处/分数/摘录")
    note: str | None = Field(default=None, description="引用不完整等提示，来自执行记录")
    result_status: str | None = Field(default=None, description="success / need_input / fail")
    exec_id: int | None = None
    token_in: int | None = None
    token_out: int | None = None
    create_at: datetime


class ChatAskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000, description="问题")
    session_id: int | None = Field(default=None, description="不传则新建会话")
    model: str | None = Field(default=None, description="不传用默认模型")
    top_k: int | None = Field(default=None, ge=1, le=10, description="检索片段数，不传用配置值")


class ChatAskOut(BaseModel):
    """一次提问的完整结果：会话 + 两条消息 + 本次检索命中的片段。"""

    session: ChatSessionOut
    question: ChatMessageOut
    answer: ChatMessageOut
    hits: list[dict] = Field(default_factory=list, description="本次检索命中片段，供依据出处展示")
    insufficient: bool = Field(description="资料不足（未调用大模型）")
    grounded: bool = Field(description="回答带有效引用且未自称资料不足")
    note: str | None = None
    took_ms: int = 0
    model: str | None = None


class ChatModelOut(BaseModel):
    model_name: str
    display_name: str
    provider: str
    is_default: int = 0


class ChatHistoryOut(BaseModel):
    session: ChatSessionOut
    items: list[ChatMessageOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 50
