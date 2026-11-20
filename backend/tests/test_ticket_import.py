"""工单批量导入解析与部分成功语义的离线回归。"""

import io

import pytest
from openpyxl import Workbook

from app.core.exceptions import BizException
from app.utils.ticket_import import parse_ticket_file


def test_csv_chinese_header_and_bom():
    # 专业组列是旧模板遗留：报单阶段不分组，该列被静默丢弃，不进建单入参
    data = "\ufeff标题,描述,专业组,园区\n打印机卡纸,4楼卡纸,desk,东区园区\n".encode("utf-8")
    rows = parse_ticket_file(data, "t.csv")
    assert rows == [
        {
            "title": "打印机卡纸",
            "description": "4楼卡纸",
            "reporter_campus": "EAST",
        }
    ]


def test_csv_english_header_and_campus_passthrough():
    data = b"title,group,campus\nVPN down,network,HQ\n"
    rows = parse_ticket_file(data, "t.csv")
    assert rows[0]["title"] == "VPN down"
    assert "group_code" not in rows[0]
    assert rows[0]["reporter_campus"] == "HQ"


def test_csv_gbk_encoding():
    data = "标题,描述\n打印机,卡纸\n".encode("gbk")
    rows = parse_ticket_file(data, "t.csv")
    assert rows[0]["title"] == "打印机"


def test_xlsx_first_sheet_and_skip_blank_rows():
    wb = Workbook()
    ws = wb.active
    ws.append(["标题", "专业组"])
    ws.append(["A", "desk"])
    ws.append([None, None])  # 尾部空白行
    ws.append(["B", "network"])
    buf = io.BytesIO()
    wb.save(buf)
    rows = parse_ticket_file(buf.getvalue(), "t.xlsx")
    assert [r["title"] for r in rows] == ["A", "B"]


def test_missing_title_column_rejected():
    data = "描述,专业组\nxxx,desk\n".encode()
    with pytest.raises(BizException):
        parse_ticket_file(data, "t.csv")


def test_unsupported_extension_rejected():
    with pytest.raises(BizException):
        parse_ticket_file(b"x", "t.pdf")
