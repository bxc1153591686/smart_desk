"""工单批量导入的文件解析（CSV / XLSX）。

只负责"文件 → 行字典"，不做业务校验（分组是否存在、标题长度等交给 Service 的
TicketCreateIn + _ensure_group），这样解析层无数据库依赖、可离线单测。

表头同时接受中文与英文别名，园区接受中文名并归一到代码（HQ/EAST/WEST），
避免 Excel 里写"东区园区"却存成无法统计的自由文本。
"""

from __future__ import annotations

import csv
import io

from openpyxl import load_workbook

from app.core.exceptions import BizException, ErrorCode

# 表头别名 → 规范字段名。比较时去掉空格/大小写/全角括号内容。
_HEADER_ALIASES: dict[str, str] = {
    "标题": "title",
    "工单标题": "title",
    "title": "title",
    "描述": "description",
    "说明": "description",
    "描述说明": "description",
    "description": "description",
    "专业组": "group_code",
    "分组": "group_code",
    "group": "group_code",
    "groupcode": "group_code",
    "园区": "reporter_campus",
    "所属园区": "reporter_campus",
    "campus": "reporter_campus",
    "reportercampus": "reporter_campus",
    "报单人": "reporter_username",
    "报单人账号": "reporter_username",
    "提单人": "reporter_username",
    "reporter": "reporter_username",
    "reporterusername": "reporter_username",
}

_CAMPUS_ALIASES: dict[str, str] = {
    "总部": "HQ",
    "总部园区": "HQ",
    "hq": "HQ",
    "东区": "EAST",
    "东区园区": "EAST",
    "east": "EAST",
    "西区": "WEST",
    "西区园区": "WEST",
    "west": "WEST",
}

_FIELDS = ("title", "description", "group_code", "reporter_campus", "reporter_username")


def _norm_header(value: object) -> str:
    return "".join(str(value or "").split()).lower()


def _norm_campus(value: str) -> str:
    key = "".join(value.split()).lower()
    return _CAMPUS_ALIASES.get(key, value.strip())


def _rows_to_dicts(headers: list[object], rows: list[list[object]]) -> list[dict[str, str]]:
    mapped = [_HEADER_ALIASES.get(_norm_header(h)) for h in headers]
    if "title" not in mapped:
        raise BizException(ErrorCode.PARAM_INVALID, "文件缺少「标题」列，无法导入")

    result: list[dict[str, str]] = []
    for raw in rows:
        # 跳过整行为空的行（Excel 尾部常有空白行）
        if not any(str(c or "").strip() for c in raw):
            continue
        item: dict[str, str] = {}
        for idx, field in enumerate(mapped):
            if field is None or idx >= len(raw):
                continue
            cell = raw[idx]
            value = "" if cell is None else str(cell).strip()
            if field == "reporter_campus" and value:
                value = _norm_campus(value)
            item[field] = value
        result.append(item)
    return result


def _parse_csv(data: bytes) -> list[dict[str, str]]:
    text: str | None = None
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise BizException(ErrorCode.PARAM_INVALID, "CSV 编码无法识别，请用 UTF-8 另存")
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        raise BizException(ErrorCode.PARAM_INVALID, "CSV 文件为空")
    return _rows_to_dicts(rows[0], rows[1:])


def _parse_xlsx(data: bytes) -> list[dict[str, str]]:
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl 对损坏文件抛的异常类型很多，统一收敛
        raise BizException(ErrorCode.PARAM_INVALID, f"Excel 文件无法解析：{exc}") from exc
    try:
        ws = wb.worksheets[0] if wb.worksheets else None
        if ws is None:
            raise BizException(ErrorCode.PARAM_INVALID, "Excel 文件没有工作表")
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    if not rows:
        raise BizException(ErrorCode.PARAM_INVALID, "Excel 文件为空")
    return _rows_to_dicts(rows[0], rows[1:])


def parse_ticket_file(data: bytes, filename: str) -> list[dict[str, str]]:
    """按扩展名解析工单文件，返回规范字段的行列表。"""
    lower = (filename or "").lower()
    if lower.endswith(".csv"):
        return _parse_csv(data)
    if lower.endswith((".xlsx", ".xlsm")):
        return _parse_xlsx(data)
    raise BizException(ErrorCode.PARAM_INVALID, "仅支持 .csv / .xlsx 文件")


__all__ = ["parse_ticket_file", "_FIELDS"]
