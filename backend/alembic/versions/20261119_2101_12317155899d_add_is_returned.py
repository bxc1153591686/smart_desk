"""add is_returned

报单人验收判无效时，工单退回二线重做（状态回 assigned、保留原处理人）。
加一个可见标记 is_returned=1，让二线在列表能识别"这是用户打回重做的单"，
避免和正常新分派的单混淆（用户反馈的"原模原样返回、识别不出来"）。

Revision ID: 12317155899d
Revises: c3d7e51f8a92
Create Date: 2026-11-19 21:01:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "12317155899d"
down_revision: str | Sequence[str] | None = "c3d7e51f8a92"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "biz_ticket",
        sa.Column(
            "is_returned",
            sa.SmallInteger(),
            nullable=False,
            server_default="0",
            comment="1 曾被报单人验收判无效退回二线重做",
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("biz_ticket", "is_returned")
