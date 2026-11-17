"""管理员手工补录常见问题库（幂等，可重复运行）。

数据来源：`scripts/faq_manual_entries*.json`，由 `文档添加/知识库补充/` 的 12 篇
操作指引及 12 类工单样例提炼成可直接用于问答召回的短问答。走 `POST /api/v1/faq/entries`
管理员入口：v1 直接生效、写操作审计，不经过工单候选复核（人工撰写的内容
不需要他人背书）。新增批次只需再放一个 `faq_manual_entries_<批次>.json`，脚本
会自动按文件名顺序读取。

用法：
    python -m scripts.seed_faq_manual                 # 默认连 http://127.0.0.1:8000
    SMARTDESK_ADMIN_PASSWORD=xxx python -m scripts.seed_faq_manual
    python -m scripts.seed_faq_manual --base-url http://127.0.0.1:8000

已存在同名标题会跳过（service 层返回 400），因此重复执行不会造出重复 FAQ。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import httpx

# 仅本地演示环境的默认口令；共享部署请通过环境变量覆盖。
DEFAULT_ADMIN_PASSWORD = "Admin@123"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
API_PREFIX = "/api/v1"
DATA_FILES = sorted(Path(__file__).parent.glob("faq_manual_entries*.json"))


def main() -> None:
    parser = argparse.ArgumentParser(description="管理员手工补录常见问题库")
    parser.add_argument("--base-url", default=os.getenv("SMARTDESK_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--username", default="admin")
    args = parser.parse_args()

    entries: list[dict[str, str]] = []
    for path in DATA_FILES:
        entries.extend(json.loads(path.read_text(encoding="utf-8")))
    password = os.getenv("SMARTDESK_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
    base = args.base_url.rstrip("/") + API_PREFIX

    with httpx.Client(base_url=base, timeout=20) as client:
        resp = client.post(
            "/auth/login", json={"username": args.username, "password": password}
        )
        resp.raise_for_status()
        token = resp.json()["data"]["access_token"]
        client.headers.update({"Authorization": f"Bearer {token}"})

        created = skipped = 0
        for item in entries:
            resp = client.post("/faq/entries", json=item)
            if resp.status_code == 200:
                created += 1
                print(f"[新增] {item['title']}")
            elif resp.status_code == 400 and "已存在同名" in resp.text:
                skipped += 1
                print(f"[跳过] {item['title']}（已存在）")
            else:
                print(f"[失败] {item['title']} → {resp.status_code} {resp.text[:200]}")

        result = client.get("/faq/entries", params={"page": 1, "page_size": 1})
        total = result.json()["data"]["total"]
        print(f"\n完成：新增 {created}，跳过 {skipped}，库内生效条目共 {total} 条")


if __name__ == "__main__":
    main()
