"""工单出入参。

出参约束：提单人/处理人姓名一律脱敏（红线第 3 条），Service 统一转，不在这里做。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class TicketBrief(BaseModel):
    """历史方案命中：只给分派台做参考，不含提单人等敏感信息。"""

    id: int
    ticket_no: str
    title: str
    group_code: str
    closed_at: datetime | None = None
    reply_excerpt: str | None = Field(default=None, description="最后一次回复摘要，最多 120 字")


class TicketEventOut(BaseModel):
    id: int
    action: str
    operator_name: str | None = Field(default=None, description="已脱敏")
    summary: str | None = None
    payload: dict | None = None
    create_at: datetime


class TicketOut(BaseModel):
    id: int
    ticket_no: str
    title: str
    description: str | None = None
    group_code: str
    group_name: str
    status: str
    is_permission: int
    is_redirected: int = Field(default=0, description="1 曾被二线判错分退回")
    is_returned: int = Field(default=0, description="1 曾被报单人验收判无效退回二线重做")
    batch_id: int | None = None
    assignee_id: int | None = None
    assignee_name: str | None = Field(default=None, description="已脱敏")
    reporter_id: int | None = None
    reporter_name: str | None = Field(default=None, description="已脱敏")
    reporter_campus: str | None = None
    create_at: datetime
    closed_at: datetime | None = None


class TicketDetailOut(TicketOut):
    events: list[TicketEventOut] = Field(default_factory=list)


class TicketCreateIn(BaseModel):
    """提单入参：没有专业组字段——报单阶段不分组，由一线在分派时定组。"""

    title: str = Field(min_length=1, max_length=200, description="常极短，如「上不去」")
    description: str | None = Field(default=None, max_length=2000)
    reporter_id: int | None = Field(
        default=None, description="仅批量导入路径可指定归属；报单人/管理员一律强制绑本人"
    )
    reporter_campus: str | None = Field(default=None, max_length=32)


class TicketUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    group_code: str | None = Field(default=None, max_length=32)
    reporter_campus: str | None = Field(default=None, max_length=32)


class CandidateOut(BaseModel):
    group_code: str
    group_name: str
    score: int
    hits: list[str] = Field(default_factory=list)


class RecommendOut(BaseModel):
    ticket_id: int
    group_code: str | None
    group_name: str | None
    confidence: int
    candidates: list[CandidateOut] = Field(default_factory=list)
    is_permission: bool
    force_second_line: bool
    reason: str
    history: list[TicketBrief] = Field(default_factory=list)


class AdoptIn(BaseModel):
    group_code: str | None = Field(default=None, max_length=32, description="改派可同时改组")
    assignee_id: int = Field(gt=0, description="处理人 id")
    action: Literal["adopt", "reassign"] = "adopt"
    note: str | None = Field(default=None, max_length=500)


class RedirectIn(BaseModel):
    """二线错分处理：普通单退回待分派池；权限类单转派给账号权限组二线。

    权限类不能退回一线（红线：账号问题必须二线处理），但"派错了组"仍要能纠正，
    所以这类单走 transferee_id 直接换成账号权限组的二线，状态不回到 pending。
    """

    reason: str = Field(min_length=1, max_length=500, description="错分原因（必填，badcase 分类）")
    suggest_group_code: str | None = Field(default=None, max_length=32, description="建议专业组")
    suggest_assignee_id: int | None = Field(default=None, gt=0, description="建议处理人 id")
    transferee_id: int | None = Field(
        default=None, gt=0, description="权限类转派的接收人 id（须为账号权限组二线）"
    )


class ReplyIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000, description="按历史方案回复的内容")


class ReplySuggestionOut(BaseModel):
    """回复草稿建议：AI 只出草稿，人工确认/修改后才由 reply 接口提交。"""

    draft: str = Field(description="带引用编号的回复草稿；资料不足时是固定提示话术")
    citations: list[dict] = Field(default_factory=list, description="可核对的引用片段")
    grounded: bool = Field(default=False, description="是否真正引用了资料")
    insufficient: bool = Field(default=False, description="检索是否判定资料不足")
    note: str | None = Field(default=None, description="降级/不足原因等技术提示")
    trace_url: str | None = Field(default=None, description="LangSmith trace 深链（可选）")


class EffectivenessIn(BaseModel):
    effective: bool = Field(description="是否确认有效；无效必须写原因")
    reason: str | None = Field(default=None, max_length=200, description="无效原因")
    note: str | None = Field(default=None, max_length=500)
    faq_candidate: bool = Field(default=False, description="是否建议沉淀为 FAQ 候选（阶段三生效）")


class TicketImportDuplicate(BaseModel):
    row: int = Field(description="数据行号（含表头，从 2 开始）")
    title: str
    ticket_no: str = Field(description="已存在的工单号")


class TicketImportCheckResult(BaseModel):
    """上传前预检：只解析与查重，不建单、不落库。"""

    total: int
    duplicates: list[TicketImportDuplicate] = Field(default_factory=list)


class TicketImportError(BaseModel):
    row: int = Field(description="失败行号（含表头，从 2 开始）")
    reason: str = Field(description="失败原因")


class TicketImportResult(BaseModel):
    """批量导入结果：部分成功也照实返回，逐行列出失败原因。"""

    total: int = Field(description="数据行数（不含表头）")
    created: int = Field(description="成功建单数")
    failed: int = Field(description="失败行数")
    errors: list[TicketImportError] = Field(default_factory=list)
    ticket_nos: list[str] = Field(default_factory=list, description="新建工单号")
    skipped_ticket_nos: list[str] = Field(
        default_factory=list, description="因重复而跳过的已有工单号"
    )


class BatchOut(BaseModel):
    id: int
    batch_no: str
    source_sig: str
    group_code: str
    group_name: str
    campus: str | None = None
    window_start: datetime
    window_end: datetime
    ticket_count: int
    status: str
    confirmed_by: int | None = None
    confirmed_at: datetime | None = None
    note: str | None = None


class BatchConfirmIn(BaseModel):
    batch_id: int = Field(gt=0)
    action: Literal["confirm", "dismiss"]
    assignee_id: int | None = Field(default=None, description="确认合并时可统一指派处理人")
    note: str | None = Field(default=None, max_length=500)


class TicketStatsOut(BaseModel):
    pending: int
    permission_pending: int
    candidate_batches: int
    reviewing: int


class AssigneeOut(BaseModel):
    """可指派人员：只给分派台选人用，姓名为脱敏值。"""

    id: int
    name: str
    role_code: str
    role_name: str
    expert_group: str | None = Field(default=None, description="二线负责专业组编码")
