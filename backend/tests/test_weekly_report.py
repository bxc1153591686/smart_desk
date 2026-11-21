"""周报链路的最小单测：字段名清洗 + 出参映射。

生成链路要调模型，不适合放进单测；这里只守住两处容易回归的纯逻辑：
1. 模型偶尔把 `pending_confirm = 0` 这类字段注释写进正文，必须被清掉；
2. 详情出参要把 content / findings / exec_id 三个字段带全，否则页面指标卡会空。
"""

from datetime import date, datetime

from app.agents.runtime import _strip_field_names
from app.models.report import BizWeeklyReport
from app.services.report_service import ReportService


def test_strip_field_names_removes_json_notes() -> None:
    text = "待分派 14 单、已分派 7 单（pending_confirm = 0）；闭环率 73.9%（close_rate）。"
    cleaned = _strip_field_names(text)
    assert "pending_confirm" not in cleaned
    assert "close_rate" not in cleaned
    assert "待分派 14 单、已分派 7 单" in cleaned
    assert "闭环率 73.9%" in cleaned


def test_strip_field_names_keeps_chinese_parens() -> None:
    text = "本周新增 46 单（含权限类 6 单），闭环率 73.9%。"
    assert _strip_field_names(text) == text


def test_report_out_carries_content_and_findings() -> None:
    report = BizWeeklyReport(
        id=7,
        days=7,
        period_start=date(2026, 11, 14),
        period_end=date(2026, 11, 21),
        status="success",
        content="**近 7 天概况**\n新增 46 单",
        findings={"created": 46, "closed": 34, "close_rate": 73.9},
        note=None,
        model="qwen-plus",
        cost_ms=20781,
        exec_id=70,
        generated_by=2,
        generated_by_name="陈志远",
        create_at=datetime(2026, 11, 21, 9, 12),
        update_at=datetime(2026, 11, 21, 9, 12),
    )
    out = ReportService._out(report)
    assert out.id == 7
    assert out.content and "新增 46 单" in out.content
    assert out.findings == {"created": 46, "closed": 34, "close_rate": 73.9}
    assert out.exec_id == 70
    assert out.generated_by_name == "陈志远"
