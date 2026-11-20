"""本地开发/联调数据初始化：一条命令把演示数据摆到位（幂等，可重复运行）。

数据库结构与账号权限不归这个脚本管——那是 `alembic upgrade head` 与
`deploy/sql/01..05` 的职责。这里只处理"数据看起来像真的"：
历史工单、处理人纠偏、FAQ 操作指引、待复核候选。

四步各自幂等，重复执行不会造重复数据：

    1. seed_demo_history          已闭环历史工单（不同工程师署名，历史回复参考用）
    2. fix_demo_assignee          早期演示单的处理人与专业组错配纠正
    3. seed_faq_manual            管理员手工补录的常见问题（走 API，需后端已启动）
    4. seed_faq_candidates_demo   待复核的 FAQ 候选（走 API，双账号，需后端已启动）

用法（在 backend 目录下）：
    uv run python -m scripts.seed_dev_data                 # 全量，后两步要求后端在跑
    uv run python -m scripts.seed_dev_data --skip-api      # 只用库内脚本，不依赖服务
    uv run python -m scripts.seed_dev_data --base-url http://127.0.0.1:8000

退出码：0 全部成功或按预期跳过；1 有步骤失败（打印失败步骤与原因）。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx
import pymysql

BACKEND_DIR = Path(__file__).resolve().parents[1]


@dataclass
class Step:
    module: str
    title: str
    needs_api: bool


STEPS = [
    Step("scripts.seed_demo_history", "历史闭环工单（历史回复参考）", needs_api=False),
    Step("scripts.fix_demo_assignee", "演示单处理人纠偏", needs_api=False),
    Step("scripts.seed_faq_manual", "FAQ 操作指引（管理员手工录入）", needs_api=True),
    Step("scripts.seed_faq_candidates_demo", "FAQ 待复核候选（双账号走审批链）", needs_api=True),
]


def _db_kwargs() -> dict:
    from app.core.config import settings

    parsed = urlparse(settings.async_database_url)
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": parsed.port or 3306,
        "user": parsed.username or "root",
        "password": unquote(parsed.password or ""),
        "database": (parsed.path or "/").lstrip("/"),
        "charset": "utf8mb4",
        "connect_timeout": 5,
    }


def _preflight() -> tuple[bool, str]:
    """账号与表是后续步骤的前提：没有账号连登录都过不去，先拦住并说清怎么补。"""
    try:
        conn = pymysql.connect(**_db_kwargs())
    except Exception as exc:  # noqa: BLE001
        return False, f"连不上数据库：{type(exc).__name__}: {exc}"
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM sys_user")
            users = cur.fetchone()[0]
    finally:
        conn.close()
    if users == 0:
        return (
            False,
            "库里没有账号：先执行 deploy/sql/03-seed-rbac.sql（角色/权限/账号），"
            "结构缺失则先 alembic upgrade head",
        )
    return True, ""


def _api_ready(base_url: str) -> bool:
    try:
        resp = httpx.get(f"{base_url}/health", timeout=3.0)
        return resp.status_code == 200
    except Exception:  # noqa: BLE001 —— 连不上就是没启动，不需要区分原因
        return False


def _run(step: Step, base_url: str) -> bool:
    cmd = [sys.executable, "-m", step.module]
    if step.needs_api:
        cmd += ["--base-url", base_url]
    # 先 flush：子进程直接写同一个 fd，父进程缓冲不清会让日志顺序错乱
    print(f"\n$ {' '.join(cmd[1:])}", flush=True)
    result = subprocess.run(cmd, cwd=BACKEND_DIR, check=False)
    return result.returncode == 0


def _summary() -> None:
    conn = pymysql.connect(**_db_kwargs())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM biz_ticket")
            tickets = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM biz_ticket_event")
            events = cur.fetchone()[0]
            cur.execute(
                "SELECT COUNT(DISTINCT doc_key) FROM biz_faq_version "
                "WHERE effective_at IS NOT NULL AND is_deleted = 0"
            )
            faq_on = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM biz_faq_candidate WHERE status = 'pending'")
            pending = cur.fetchone()[0]
    finally:
        conn.close()
    print("\n库内现状：")
    print(f"  工单 {tickets} 张 / 事件 {events} 条")
    print(f"  生效 FAQ {faq_on} 条 / 待复核候选 {pending} 条")


def main() -> int:
    parser = argparse.ArgumentParser(description="本地开发数据初始化（幂等）")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--skip-api", action="store_true", help="跳过需要后端的步骤")
    args = parser.parse_args()

    ok, reason = _preflight()
    if not ok:
        print(f"[✗] 前置检查未通过：{reason}")
        return 1

    api_ok = False if args.skip_api else _api_ready(args.base_url)
    if not args.skip_api and not api_ok:
        print(f"[!] {args.base_url} 没有响应，跳过需要接口的两步（先启动后端再跑一次即可）")

    failed: list[str] = []
    for step in STEPS:
        if step.needs_api and not api_ok:
            why = "--skip-api" if args.skip_api else "后端未启动"
            print(f"\n[-] {step.title}：已跳过（{why}）")
            continue
        if not _run(step, args.base_url):
            failed.append(step.title)

    _summary()
    if failed:
        print("\n[✗] 失败步骤：" + "、".join(failed))
        return 1
    print("\n[✓] 数据初始化完成（幂等：重复执行不会产生重复数据）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
