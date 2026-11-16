"""add eval run retrieval params

Revision ID: 7c5d91e2b3a4
Revises: be0af8b45f43
Create Date: 2026-11-16 11:05:00.000000

为什么加这两列：阶段二引入混合检索与查询改写后，"命中率"不再是单一变量下的数字。
同一批用例用 vector / hybrid / hybrid_rerank 各跑一次，三组结果必须能区分开，
否则汇总页会把不同实验混成一个平均值——那正是 S7 踩过的坑（同名运行被合并）。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c5d91e2b3a4"
down_revision: str | Sequence[str] | None = "be0af8b45f43"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "biz_eval_run",
        sa.Column(
            "retrieval_mode",
            sa.String(length=20),
            nullable=True,
            comment="本次运行使用的检索方式：vector / hybrid / hybrid_rerank；换方式结果不可比",
        ),
    )
    op.add_column(
        "biz_eval_run",
        sa.Column(
            "expand_query",
            sa.SmallInteger(),
            server_default="0",
            nullable=False,
            comment="1 本次运行启用了同义扩写（同一用例会多发 1 次改写 + N 次检索）",
        ),
    )
    # 历史行确实是纯向量检索（那时还没有混合检索），回填 "vector" 是如实标注而不是猜
    op.execute("UPDATE biz_eval_run SET retrieval_mode = 'vector' WHERE retrieval_mode IS NULL")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("biz_eval_run", "expand_query")
    op.drop_column("biz_eval_run", "retrieval_mode")
