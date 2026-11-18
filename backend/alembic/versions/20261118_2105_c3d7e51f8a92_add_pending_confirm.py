"""add pending_confirm status

引入报单人验收环节：二线回复后工单进入 pending_confirm（待报单人确认），
报单人确认有效才关单，反馈无效则退回原处理人。CHECK 约束需放开新状态。

Revision ID: c3d7e51f8a92
Revises: a7f3c21d90be
Create Date: 2026-11-18 21:05:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d7e51f8a92"
down_revision: str | Sequence[str] | None = "a7f3c21d90be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW = "'pending','assigned','processing','replied','reviewing','pending_confirm','closed'"
_OLD = "'pending','assigned','processing','replied','reviewing','closed'"


def upgrade() -> None:
    op.drop_constraint("ck_biz_ticket_ticket_status_enum", "biz_ticket", type_="check")
    op.create_check_constraint(
        "ck_biz_ticket_ticket_status_enum",
        "biz_ticket",
        f"status IN ({_NEW})",
    )


def downgrade() -> None:
    op.drop_constraint("ck_biz_ticket_ticket_status_enum", "biz_ticket", type_="check")
    op.create_check_constraint(
        "ck_biz_ticket_ticket_status_enum",
        "biz_ticket",
        f"status IN ({_OLD})",
    )
