#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""check_desensitize.py — PreToolUse 钩子（matcher: Write|Edit）

拦截目标（02 方案 5.2，由医疗版"患者身份证"改为本项目"工单文本中的员工姓名/工号"）：
  1. 出参字段直接挂原始姓名/工号/手机号，未经过 desensitize() / mask_* 处理
  2. 代码中硬编码真实姓名等个人明文

入参：stdin 读 JSON（utf-8-sig，循环剥离残留 BOM），取 tool_input.file_path 与
      tool_input.content / new_string
命中拦截：原因 print 到 stderr，exit(2)；放行 exit(0)。
解析失败：stderr 留痕「hook 输入解析失败：<原因>」后按放行处理（exit 0）。
运行方式：系统 Python（3.12，仅标准库）直接执行，不依赖项目 uv 环境。
可独立执行：echo '{"tool_input":{"file_path":"backend/app/services/ticket.py","content":"return {\\"user_name\\": raw_name}"}}' | python .codebuddy/hooks/check_desensitize.py
"""
from __future__ import annotations

import json
import re
import sys

# 敏感字段名（出参不得明文）
SENSITIVE_FIELD = (
    r"(?:real_?name|user_?name|employee_?name|emp_?name"
    r"|emp_?no|employee_?no|job_?no|job_?number"
    r"|mobile|phone|tel|id_?card)"
)

# 键值对 / 关键字参数 / 赋值三种写法
FIELD_PATTERN = re.compile(
    rf"""["']?{SENSITIVE_FIELD}["']?\s*[:=]\s*(?P<expr>[^,}}\]\n]+)""",
    re.IGNORECASE,
)

# 已脱敏的表达式特征
MASKED = re.compile(
    r"(desensitize|desensitized|mask|masked|redact|encrypt|\*{2,}|None\b|null\b)",
    re.IGNORECASE,
)

# 类型声明 / 建模声明，不是明文出参，跳过
TYPE_ONLY = re.compile(
    r"^(?:(?:str|int|float|bool|any|string|number|boolean|unknown|object|"
    r"varchar|char|text|bigint|int|smallint|tinyint|datetime|timestamp|date|"
    r"decimal|json|uuid|bytes)\b[\w\[\](), ]*)$",
    re.IGNORECASE,
)
# ORM / Schema 声明前缀，跳过
DECL_PREFIX = re.compile(
    r"^(?:Column\(|mapped_column\(|Field\(|relationship\(|Index\(|sa\.)",
    re.IGNORECASE,
)

# 硬编码姓名（2~4 个汉字的姓名字面量赋值给姓名类字段）
HARDCODED_NAME = re.compile(
    rf"""["']?{SENSITIVE_FIELD}["']?\s*[:=]\s*["'][\u4e00-\u9fa5]{{2,4}}["']""",
    re.IGNORECASE,
)

# 只对代码文件生效；文档、钩子自身、测试夹具跳过
CODE_SUFFIXES = (
    ".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".java", ".kt", ".go", ".sql",
)
SKIP_PATH_PARTS = (".codebuddy/hooks/", ".codebuddy\\hooks\\")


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


def should_check(file_path: str) -> bool:
    path = (file_path or "").replace("\\", "/")
    if not path:
        return True  # 没给路径时仍按内容检查
    lowered = path.lower()
    if any(part.replace("\\", "/") in path for part in SKIP_PATH_PARTS):
        return False
    return lowered.endswith(CODE_SUFFIXES)


def collect_content(tool_input: dict) -> str:
    chunks = []
    for key in ("content", "new_string", "new_str", "code"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            chunks.append(value)
    return "\n".join(chunks)


def check(text: str) -> str | None:
    """返回拦截原因；None 表示放行。"""
    for match in HARDCODED_NAME.finditer(text):
        return (
            "[check_desensitize] 拦截：检测到硬编码员工姓名明文 "
            f"`{match.group(0).strip()}`。按硬规则 3，员工姓名/工号不得硬编码，"
            "必须走 desensitize() 脱敏。"
        )

    for match in FIELD_PATTERN.finditer(text):
        expr = match.group("expr").strip()
        if not expr or expr.startswith(("//", "#")):
            continue
        if MASKED.search(expr) or TYPE_ONLY.match(expr) or DECL_PREFIX.match(expr):
            continue
        return (
            "[check_desensitize] 拦截：敏感字段 `"
            f"{match.group(0).strip()}` 直接输出原始值，未经 desensitize()/mask_* 处理。"
            "按硬规则 3，工单与用户相关出参必须脱敏。"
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

    file_path = tool_input.get("file_path") or tool_input.get("path") or ""
    if not isinstance(file_path, str):
        file_path = ""
    if not should_check(file_path):
        return 0

    content = collect_content(tool_input)
    if not content:
        return 0

    reason = check(content)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
