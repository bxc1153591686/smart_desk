"""回填历史「验收判无效退回」工单的 is_returned 标记（幂等，可重复运行）。

背景：is_returned 字段是 2026-11-19 新增的（迁移 12317155899d）。
在加字段之前，报单人验收点「退回重做」只写了 confirm 事件（payload.effective=false），
工单本身没打标记，二线在列表看到的是普通「已分派」单，无法识别是用户打回的。

本脚本把「有 effective=false 的 confirm 事件、但 is_returned=0」的历史单补标记为 1。
新代码在 confirm() 无效分支已直接置 1，所以本脚本只需跑一次补历史数据，
之后重复运行会因为 WHERE is_returned=0 而改 0 行（幂等）。

用法：
    cd backend && ./.venv/Scripts/python.exe -m scripts.fix_returned_flag
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlparse

import pymysql


def db_config() -> dict:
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
            cur.execute(
                "UPDATE biz_ticket SET is_returned=1 "
                "WHERE is_returned=0 AND id IN ("
                "  SELECT id FROM ("
                "    SELECT t.id FROM biz_ticket t "
                "    JOIN biz_ticket_event ev ON ev.ticket_id=t.id "
                "    WHERE ev.action='confirm' AND ev.payload LIKE %s"
                "  ) AS sub"
                ")",
                ('%"effective": false%',),
            )
            affected = cur.rowcount
        conn.commit()
        print(f"回填 is_returned 行数：{affected}")
        print("（幂等：再次运行应显示 0 行）")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
