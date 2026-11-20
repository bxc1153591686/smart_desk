"""修正「权限类但不在账号权限组」的历史工单（幂等，可重复运行）。

背景：is_permission 曾经是粘性标记——建单选过账号组就置 1，之后改派到别的组
也不重算，于是留下两类脏单：

  A. 确实是账号/权限问题，却被改派到桌面等组。二线既不能退回一线（红线：
     账号问题必须二线处理），又不该处理账号问题，这张单彻底卡死；
  B. 其实是设备故障（如门禁卡芯片损坏），只因建单选过账号组被标成权限类，
     二线看不到「错分退回」，只能硬着头皮处理。

修法与线上 adopt/update 的新口径一致：
  A → 归位到 account 组、清空处理人、回到 pending，由一线重新派给账号组二线；
  B → 清掉 is_permission，保留分组与处理人，二线可正常退回。

每笔写一条 fix_permission 事件，留下改判依据，便于日后回溯"为什么这单的
类型变了"。

用法：
    cd backend && uv run python -m scripts.fix_permission_flags --dry-run
    cd backend && uv run python -m scripts.fix_permission_flags
"""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select

from app.core.deps import SessionLocal
from app.models.ticket import BizTicket
from app.models.ticket_event import BizTicketEvent
from app.services.ticket_rules import is_permission_ticket


async def main(dry_run: bool) -> int:
    async with SessionLocal() as db:
        rows = (
            await db.scalars(
                select(BizTicket)
                .where(
                    BizTicket.is_deleted == 0,
                    BizTicket.is_permission == 1,
                    BizTicket.group_code != "account",
                )
                .order_by(BizTicket.id)
            )
        ).all()

        if not rows:
            print("没有需要修正的工单：权限类均已落在「账号权限」组。")
            return 0

        print(f"发现 {len(rows)} 张「权限类但不在账号组」的工单：\n")
        moved, cleared = 0, 0
        for ticket in rows:
            real_permission = is_permission_ticket(ticket.title, ticket.description)
            if real_permission:
                moved += 1
                print(
                    f"  [归位] {ticket.ticket_no} {ticket.title}\n"
                    f"         {ticket.group_code} → account，处理人清空，{ticket.status} → pending"
                )
                if not dry_run:
                    from_group = ticket.group_code
                    from_status = ticket.status
                    ticket.group_code = "account"
                    ticket.assignee_id = None
                    ticket.status = "pending"
                    db.add(
                        BizTicketEvent(
                            ticket_id=ticket.id,
                            action="fix_permission",
                            operator_id=None,
                            operator_name="system",
                            summary="权限类工单归位到「账号权限」组，退回待分派重派",
                            payload={
                                "mode": "fix_group",
                                "reason": "标题/描述命中账号权限语义，原先被改派到了其他组",
                                "from_group": from_group,
                                "to_group": "account",
                                "from_status": from_status,
                                "to_status": "pending",
                            },
                        )
                    )
            else:
                cleared += 1
                print(
                    f"  [清标记] {ticket.ticket_no} {ticket.title}\n"
                    "         不是权限问题（无账号/权限语义），is_permission 1 → 0，"
                    f"保留 {ticket.group_code}"
                )
                if not dry_run:
                    ticket.is_permission = 0
                    db.add(
                        BizTicketEvent(
                            ticket_id=ticket.id,
                            action="fix_permission",
                            operator_id=None,
                            operator_name="system",
                            summary="标题/描述不含账号权限语义，取消权限类标记",
                            payload={
                                "mode": "clear_flag",
                                "reason": "建单选过账号组导致误标，实际是设备故障",
                                "group_code": ticket.group_code,
                            },
                        )
                    )

        print(f"\n合计：归位 {moved} 张 · 清标记 {cleared} 张")
        if dry_run:
            print("（--dry-run 预演，未写库）")
            return 0

        await db.commit()
        print("已提交。再次运行应为 0 张（幂等）。")
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="修正权限类标记与分组不一致的工单")
    parser.add_argument("--dry-run", action="store_true", help="只打印将要做的改动，不写库")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.dry_run)))
