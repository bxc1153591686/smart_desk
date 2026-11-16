"""add eval run top1_eval

Revision ID: 3f8a1c9d5e2b
Revises: 8d2e4f6a1b7c
Create Date: 2026-11-16 12:10:00.000000

为什么要一个"算没算过首位命中"的标记：用例的 `expected_doc` 是后补的，历史批次跑的时候
还没有这个字段，它们的 `top1_hit` 全是 0。页面拿这些 0 去算首位命中率，会得到一个 0%
——读起来是"一条都没排对"，实际是"那批根本没测这一项"。宁可显示"—"，也不能给假数字。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3f8a1c9d5e2b"
down_revision: str | Sequence[str] | None = "8d2e4f6a1b7c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "biz_eval_run",
        sa.Column(
            "top1_eval",
            sa.SmallInteger(),
            server_default="0",
            nullable=False,
            comment="1 本次运行计算了首位命中；0 表示用例当时没填预期文档（统计时应显示未测）",
        ),
    )
    # top1_hit=1 只可能来自"真的算了"：按证据回填，其余保持 0（未测）。
    # 不能把所有历史行都标成 1——那会把"没测"伪装成"测了但没中"，正好是反方向的错。
    op.execute("UPDATE biz_eval_run SET top1_eval = 1 WHERE top1_hit = 1")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("biz_eval_run", "top1_eval")
