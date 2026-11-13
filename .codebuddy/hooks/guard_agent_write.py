#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""guard_agent_write.py — PreToolUse 钩子（matcher: Bash|Write，本项目新增）

拦截目标（02 方案 5.2）：
  1. 调用 faq_propose 等写工具时缺人工确认标记（confirm 必须由人工确认接口写入 true）
  2. 对 biz_ticket.status / biz_faq_version 的直接 UPDATE（绕过 Service 层状态机与复核流程）

入参：stdin 读 JSON（utf-8-sig，循环剥离残留 BOM），取 tool_input.command / content
命中拦截：原因 print 到 stderr，exit(2)；放行 exit(0)。
解析失败：stderr 留痕「hook 输入解析失败：<原因>」后按放行处理（exit 0）。
运行方式：系统 Python（3.12，仅标准库）直接执行，不依赖项目 uv 环境。
可独立执行：echo '{"tool_input":{"file_path":"backend/app/ai/agents/plan_execute_faq.py","content":"faq_propose(payload)"}}' | python .codebuddy/hooks/guard_agent_write.py

新增写工具时必须同步本文件的 WRITE_TOOLS，否则视为绕过。
"""
from __future__ import annotations

import json
import re
import sys

# 写工具清单（对齐 docs/规范/agent_spec.md，写·需确认类）
WRITE_TOOLS = ("faq_propose", "faq_publish", "faq_apply")

# 人工确认标记：仅允许人工确认接口写入，Agent 侧必须是显式确认值
CONFIRM_MARK = re.compile(
    r"""(?:
        confirm\w*\s*[:=]\s*(?:True|true|"true"|'true'|1)
      | "confirm"\s*:\s*true
      | is_confirmed\s*[:=]\s*(?:True|true)
      | confirm_token\s*[:=]\s*["'][^"']+["']
    )""",
    re.VERBOSE,
)

# 直接 UPDATE 业务状态字段
DIRECT_UPDATE_TICKET_STATUS = re.compile(
    r"UPDATE\s+`?biz_ticket`?[\s\S]{0,300}?\bstatus\b",
    re.IGNORECASE,
)
DIRECT_UPDATE_FAQ_VERSION = re.compile(
    r"UPDATE\s+`?biz_faq_version`?",
    re.IGNORECASE,
)

# 调用窗口：命中工具名后向后看的字符数，用于判断是否带确认标记
WINDOW = 300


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


def collect_text(tool_input: dict) -> str:
    chunks = []
    for key in ("command", "content", "new_string", "new_str", "code"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            chunks.append(value)
    return "\n".join(chunks)


def check(text: str) -> str | None:
    """返回拦截原因；None 表示放行。"""
    if DIRECT_UPDATE_TICKET_STATUS.search(text):
        return (
            "[guard_agent_write] 拦截：检测到对 biz_ticket.status 的直接 UPDATE。"
            "工单状态只能经 Service 层状态机 + 人工确认接口变更（硬规则 1/4）。"
        )
    if DIRECT_UPDATE_FAQ_VERSION.search(text):
        return (
            "[guard_agent_write] 拦截：检测到对 biz_faq_version 的直接 UPDATE。"
            "FAQ 版本只增不减，生效必须走 /faq/candidates/{id}/confirm 人工确认接口。"
        )

    for tool in WRITE_TOOLS:
        for match in re.finditer(rf"\b{re.escape(tool)}\s*\(", text):
            window = text[match.start(): match.start() + WINDOW]
            if CONFIRM_MARK.search(window):
                continue
            return (
                f"[guard_agent_write] 拦截：写工具 {tool}() 缺少人工确认标记。"
                'confirm 只能由人工确认接口写入 true（Agent 侧禁止自行置 true），'
                "且写操作只能经 REST 确认接口落地（A-05/C-04）。"
            )
    return None


def main() -> int:
    _reconfigure_stderr()

    payload = read_payload()
    if payload is None:
        return 0

    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0

    text = collect_text(tool_input)
    if not text:
        return 0

    reason = check(text)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
