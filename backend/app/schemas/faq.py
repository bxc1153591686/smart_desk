"""FAQ 出入参（api_spec：/api/v1/faq/candidates、/faq/versions）。

出参红线：起草人/复核人/生效操作人姓名一律 mask_name()，在 Service 统一转。
"""

from datetime import datetime

from pydantic import BaseModel, Field

CANDIDATE_STATUS_LABEL = {
    "pending": "待复核",
    "approved": "已生效",
    "rejected": "已驳回",
}


class FaqCandidateOut(BaseModel):
    id: int
    title: str
    content: str
    source_event_ids: list | None = Field(default=None, description="来源工单事件 id，用于溯源")
    status: str
    proposer_id: int | None = None
    proposer_name: str | None = Field(default=None, description="已脱敏")
    reviewer_id: int | None = None
    reviewer_name: str | None = Field(default=None, description="已脱敏")
    reviewed_at: datetime | None = None
    review_remark: str | None = None
    create_at: datetime


class FaqCandidateCreateIn(BaseModel):
    """人工起草候选（对应权限 faq:propose；Agent 起草在阶段三走 faq_propose 工具）。"""

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4000)
    source_event_ids: list[int] | None = Field(default=None, description="来源事件 id，可空")


class FaqConfirmIn(BaseModel):
    """复核生效【人工确认点】：复核人可在生效前修订标题与内容，内容快照以修订后的为准。"""

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4000)
    doc_key: str | None = Field(
        default=None,
        max_length=64,
        description="归入既有 FAQ 条目时传其 doc_key（生成新版本）；留空则新建条目 v1",
    )
    remark: str | None = Field(default=None, max_length=500)


class FaqRejectIn(BaseModel):
    remark: str = Field(min_length=1, max_length=500, description="驳回原因，必填")


class FaqVersionOut(BaseModel):
    id: int
    doc_key: str
    version_no: int
    candidate_id: int | None = None
    title: str
    content: str
    effective_at: datetime | None = None
    created_by: int | None = None
    created_by_name: str | None = Field(default=None, description="已脱敏")
    create_at: datetime


class FaqEntryCreateIn(BaseModel):
    """管理员手工新增 FAQ：不进入候选复核，直接生效为 v1。"""

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4000)


class FaqEntryUpdateIn(BaseModel):
    """管理员编辑 FAQ：不原地改版本，生成 v(n+1)，旧版本保留可对比。"""

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4000)


class FaqEntryOut(BaseModel):
    """版本库条目行：一个 doc_key 一行，展示现行版本（version_no 最大者）。"""

    doc_key: str
    latest_version: int
    title: str
    content: str = Field(default="", description="现行版本正文，供列表预览与问答召回")
    source: str = Field(default="ticket", description="ticket 工单沉淀 / manual 管理员手工录入")
    effective_at: datetime | None = None
    create_at: datetime


class FaqVersionDiffOut(BaseModel):
    doc_key: str
    base_version: int
    target_version: int
    diff: list[str] = Field(default_factory=list, description="unified diff 行，含 +/-/@@ 标记")
