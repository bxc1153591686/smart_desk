"""add eval top1 hit

Revision ID: 8d2e4f6a1b7c
Revises: 7c5d91e2b3a4
Create Date: 2026-11-16 11:32:00.000000

为什么加"首位命中"：阶段二把 16 条用例在三种检索方式下各跑了一遍，命中率全是 16/16，
说明这套 4 篇文档的语料对"命中率"已经饱和，它再也分辨不出排序质量的好坏。
首位命中（排序第一的片段是否来自预期文档）是饱和之后唯一还能读出差异的口径：
混合检索与重排改的正是排序，而不是"有没有召回到"。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8d2e4f6a1b7c"
down_revision: str | Sequence[str] | None = "7c5d91e2b3a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "biz_eval_case",
        sa.Column(
            "expected_doc",
            sa.String(length=200),
            nullable=True,
            comment="预期首位命中的文档名（子串匹配）：用于「首位命中率」，不填则不参与统计",
        ),
    )
    op.add_column(
        "biz_eval_run",
        sa.Column(
            "top1_hit",
            sa.SmallInteger(),
            server_default="0",
            nullable=False,
            comment="1 排序第一的片段来自预期文档；衡量排序质量（命中率饱和时才有区分度）",
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("biz_eval_run", "top1_hit")
    op.drop_column("biz_eval_case", "expected_doc")
