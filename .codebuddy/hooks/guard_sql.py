#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""guard_sql.py — PreToolUse 钩子（matcher: Bash）

拦截目标（02 方案 5.2）：
  1. 高危 SQL：DROP / ALTER / TRUNCATE
  2. mysql 客户端直执行：mysql -e "..." / mysql --execute

入参：stdin 读 JSON（utf-8-sig，循环剥离残留 BOM），取 tool_input.command
      （兼容 content / new_string / code）
命中拦截：原因 print 到 stderr，exit(2)；放行 exit(0)。
解析失败：stderr 留痕「hook 输入解析失败：<原因>」后按放行处理（exit 0）。
运行方式：系统 Python（3.12，仅标准库）直接执行，不依赖项目 uv 环境。
可独立执行：echo '{"tool_input":{"command":"mysql -e \\"DROP TABLE biz_ticket\\""}}' | python .codebuddy/hooks/guard_sql.py
"""
from __future__ import annotations

import json
import re
import sys

# 高危 DDL，按词边界匹配，避免 "dropdown" 之类误伤
DANGEROUS_DDL = re.compile(r"\b(DROP|ALTER|TRUNCATE)\b", re.IGNORECASE)
# 数据库客户端
DB_CLIENT = re.compile(r"\bmysql(?:admin|dump|sh)?\b", re.IGNORECASE)
# 客户端直执行参数
EXEC_FLAG = re.compile(r"(?:^|\s)(?:-e|--execute)(?:\s|=|$)", re.IGNORECASE)

REASON_DDL = (
    "[guard_sql] 拦截：检测到高危 SQL（DROP/ALTER/TRUNCATE）。"
    "按 CODEBUDDY.md 硬规则 4，数据库变更须先输出 SQL 脚本并由人工确认后执行。"
)
REASON_CLIENT = (
    "[guard_sql] 拦截：检测到 mysql 客户端直执行（-e/--execute）。"
    "禁止命令行直连执行 SQL，请改用脚本 + 人工确认流程。"
)


def _reconfigure_stderr() -> None:
    """Windows 控制台默认 GBK，拦截原因需按 utf-8 输出。"""
    try:
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass


def read_stdin_text() -> str:
    """按 utf-8-sig 读 stdin，并循环剥离残留 BOM（PowerShell 会写双重 BOM）。"""
    data = sys.stdin.buffer.read()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
    while True:
        cleaned = text.lstrip("\ufeff").rstrip("\ufeff").strip()
        if cleaned == text:
            return cleaned
        text = cleaned


def brief(raw: str, limit: int = 80) -> str:
    """输入前 80 字符的 repr（截断），用于定位 BOM/编码问题，避免整段打印敏感路径。"""
    head = raw[:limit]
    suffix = "..." if len(raw) > limit else ""
    return f"{head!r}{suffix}"


def read_payload() -> dict | None:
    """解析钩子入参；失败时 stderr 留痕并按放行处理，绝不静默。"""
    raw = read_stdin_text()
    if not raw:
        # 区分「钩子没被调用」与「解析失败」：两者退出码都是 0，只能靠 stderr 分辨
        print("hook 输入为空", file=sys.stderr)
        return None
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"hook 输入解析失败：{exc}；原文前 80 字符={brief(raw)}", file=sys.stderr)
        return None
    if not isinstance(payload, dict):
        print(
            f"hook 输入解析失败：顶层不是 JSON 对象；原文前 80 字符={brief(raw)}",
            file=sys.stderr,
        )
        return None
    return payload


def read_texts(payload: dict) -> list[str]:
    """从钩子入参中提取需要检查的文本片段。"""
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return []
    texts = []
    for key in ("command", "content", "new_string", "code"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            texts.append(value)
    return texts


def check(text: str) -> str | None:
    """返回拦截原因；None 表示放行。"""
    if DB_CLIENT.search(text) and EXEC_FLAG.search(text):
        return REASON_CLIENT
    match = DANGEROUS_DDL.search(text)
    if match:
        return f"{REASON_DDL} 命中关键字：{match.group(1).upper()}"
    return None


def main() -> int:
    _reconfigure_stderr()

    payload = read_payload()
    if payload is None:
        return 0

    for text in read_texts(payload):
        reason = check(text)
        if reason:
            print(reason, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
