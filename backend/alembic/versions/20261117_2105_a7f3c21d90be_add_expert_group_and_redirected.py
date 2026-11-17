"""add expert_group and is_redirected

给二线工程师绑定专业组（推荐器/回退下拉按组过滤），
给工单打错分退回标记（一线待分派队列置顶红标）。

Revision ID: a7f3c21d90be
Revises: 3f8a1c9d5e2b
Create Date: 2026-11-17 21:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7f3c21d90be"
down_revision: str | Sequence[str] | None = "3f8a1c9d5e2b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "sys_user",
        sa.Column(
            "expert_group",
            sa.String(32),
            nullable=True,
            comment="二线工程师负责的专业组编码；非二线为空",
        ),
    )
    op.add_column(
        "biz_ticket",
        sa.Column(
            "is_redirected",
            sa.SmallInteger(),
            nullable=False,
            server_default="0",
            comment="1 曾被二线判错分退回（一线队列红标提示）",
        ),
    )
    op.create_index("ix_biz_ticket_redirected", "biz_ticket", ["is_redirected", "status"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_biz_ticket_redirected", table_name="biz_ticket")
    op.drop_column("biz_ticket", "is_redirected")
    op.drop_column("sys_user", "expert_group")
