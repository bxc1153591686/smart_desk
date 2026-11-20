"""修正早期演示单的"处理人与专业组错配"（幂等，可重复运行）。

背景：早期一批演示单（TS-20261113-00xx / TS-20261116-00xx）建单时把
assignee_id 几乎全写死成周建国（desk 桌面终端组），导致 network/app/account
组的单挂着桌面工程师，违反"二线只处理自己专业组"的隔离规则。演示时
登录吴磊（network）能看到周建国处理的网络单，看起来像隔离失效。

修正：按每张单的 group_code 找到该组二线工程师，改 assignee_id；
事件流里"指派给 周*国"文本同步改成该组工程师的脱敏姓名。
只处理这批号段，且只改 group 与 assignee 组不一致的行，重复运行无副作用。

用法：
    cd backend && ./.venv/Scripts/python.exe -m scripts.fix_demo_assignee
"""

from __future__ import annotations

from urllib.parse import unquote, urlparse

import pymysql

# 专业组 → 该组二线工程师登录名（从 03-seed-rbac.sql 的 expert_group 绑定）
GROUP_ENGINEER = {
    "desk": "secondline",       # 周建国
    "network": "secondline02",  # 吴磊
    "app": "secondline03",      # 郑雪
    "account": "secondline04",  # 冯涛
    "hardware": "secondline05", # 许静
}

# 只修这批早期号段，避免误伤其它来源的工单
TICKET_PREFIXES = ("TS-20261113-", "TS-20261116-")


def _mask(name: str) -> str:
    """姓名脱敏：周建国 → 周*国，与事件流现有格式一致。"""
    if len(name) <= 2:
        return name
    return name[0] + "*" + name[-1]


def db_config() -> dict:
    from pathlib import Path

    env_path = Path(__file__).resolve().parents[2] / ".env"
    url = None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASE_URL="):
            url = line.split("=", 1)[1].strip().strip('"').strip("'")
            break
    if not url:
        raise SystemExit("未找到 DATABASE_URL")
    parsed = urlparse(url)
    return {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 3306,
        "user": parsed.username or "root",
        "password": unquote(parsed.password or ""),
        "database": parsed.path.lstrip("/"),
        "charset": "utf8mb4",
    }


def main() -> None:
    conn = pymysql.connect(**db_config())
    try:
        with conn.cursor() as cur:
            # 工程师登录名 → (id, 脱敏姓名)
            cur.execute(
                "SELECT u.id, u.username, u.name FROM sys_user u "
                "JOIN sys_role r ON r.id=u.role_id AND r.is_deleted=0 "
                "WHERE r.code='secondline' AND u.expert_group IS NOT NULL"
            )
            engineers = {row[1]: (row[0], row[2]) for row in cur.fetchall()}
            missing = set(GROUP_ENGINEER.values()) - set(engineers)
            if missing:
                raise SystemExit(f"缺少二线工程师账号：{missing}，请先执行 03-seed-rbac.sql")

            like = [p + "%" for p in TICKET_PREFIXES]
            where = " OR ".join(["ticket_no LIKE %s"] * len(like))
            cur.execute(
                f"SELECT id, ticket_no, group_code, assignee_id FROM biz_ticket WHERE {where}",
                like,
            )
            rows = cur.fetchall()

        fixed_tickets = 0
        fixed_events = 0
        with conn.cursor() as cur:
            for tid, _ticket_no, group, old_assignee in rows:
                engineer = engineers.get(GROUP_ENGINEER.get(group, ""))
                if engineer is None:
                    continue  # 未知专业组，跳过不动
                eng_id, eng_name = engineer
                # 1) 修正工单处理人
                if old_assignee != eng_id:
                    cur.execute(
                        "UPDATE biz_ticket SET assignee_id=%s WHERE id=%s", (eng_id, tid)
                    )
                    fixed_tickets += 1
                # 2) 修正事件流"指派给 XXX"文本（含脱敏姓名），只改 adopt 事件
                cur.execute(
                    "SELECT id, summary FROM biz_ticket_event "
                    "WHERE ticket_id=%s AND action='adopt' AND summary LIKE %s",
                    (tid, "指派给%"),
                )
                for eid, summary in cur.fetchall():
                    new_summary = f"指派给 {_mask(eng_name)}"
                    if summary != new_summary:
                        cur.execute(
                            "UPDATE biz_ticket_event SET summary=%s WHERE id=%s",
                            (new_summary, eid),
                        )
                        fixed_events += 1
        conn.commit()
        print(f"修正完成：工单处理人 {fixed_tickets} 处，分派事件文本 {fixed_events} 处")
        print("（幂等：再次运行应显示 0 处）")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
