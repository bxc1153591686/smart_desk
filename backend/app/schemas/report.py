"""运营周报出入参（api_spec：/api/v1/reports）。

列表不返回 content 与 findings：一期正文两三千字、底稿又有明细，
分页拉十期会白传几十 KB，列表只需够画"期次 + 状态"。
"""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field

STATUS_LABEL = {
    "generating": "生成中",
    "success": "已自检",
    "need_input": "自检未通过",
    "fail": "生成失败",
}


class WeeklyReportListItem(BaseModel):
    id: int
    days: int
    period_start: date
    period_end: date
    status: str
    note: str | None = None
    model: str | None = None
    cost_ms: int | None = None
    generated_by_name: str | None = None
    create_at: datetime


class WeeklyReportOut(WeeklyReportListItem):
    content: str | None = Field(default=None, description="报告正文（Markdown 四段），生成中为空")
    findings: dict[str, Any] | None = Field(
        default=None, description="数据底稿：新增/闭环/闭环率/时长/结构/疑似错分/FAQ 回流"
    )
    exec_id: int | None = Field(default=None, description="关联运行记录，可在运行台看 span")
