"""add weekly report

新增运营周报表与两个权限码（report:view / report:generate）。

为什么管理员也要显式补：种子矩阵里 admin 是 CROSS JOIN 全量拿权限，
那只在"重建库"时生效；正在跑的库不会因为多了一个权限码就自动给 admin。
FAQ 那次只补了 supervisor，是因为 admin 本来就有全部既有权限码，这次是新码。

Revision ID: 9c4b7a1e2d38
Revises: 14b57543affb
Create Date: 2026-11-21 16:45:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9c4b7a1e2d38"
down_revision: str | Sequence[str] | None = "14b57543affb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "biz_weekly_report",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column(
            "days", sa.SmallInteger(), nullable=False, comment="统计窗口天数（页面只给 7 / 30）"
        ),
        sa.Column("period_start", sa.Date(), nullable=False, comment="窗口起（含），仅用于展示"),
        sa.Column("period_end", sa.Date(), nullable=False, comment="窗口止（含），仅用于展示"),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="generating",
            nullable=False,
            comment="generating / success / need_input / fail",
        ),
        sa.Column("content", sa.Text(), nullable=True, comment="报告正文（四段）"),
        sa.Column(
            "findings",
            sa.JSON(),
            nullable=True,
            comment="数据底稿：指标明细与疑似错分样本",
        ),
        sa.Column(
            "note",
            sa.String(length=500),
            nullable=True,
            comment="自检未通过原因 / 失败原因（只存受控文案）",
        ),
        sa.Column("model", sa.String(length=64), nullable=True, comment="实际调用的模型"),
        sa.Column("cost_ms", sa.Integer(), nullable=True, comment="生成耗时毫秒"),
        sa.Column(
            "exec_id",
            sa.BigInteger(),
            nullable=True,
            comment="关联 ai_exec_record.id，可跳运行台看 span",
        ),
        sa.Column("generated_by", sa.BigInteger(), nullable=False, comment="发起人 id"),
        sa.Column(
            "generated_by_name",
            sa.String(length=64),
            nullable=False,
            comment="发起人姓名快照",
        ),
        sa.Column(
            "create_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="创建时间",
        ),
        sa.Column(
            "update_at",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
            comment="更新时间",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_biz_weekly_report")),
    )
    op.create_index(
        "ix_biz_weekly_report_days_time",
        "biz_weekly_report",
        ["days", "create_at"],
        unique=False,
    )

    # 权限码：幂等插入（重复执行不报错、不产生重复行）
    op.execute(
        """
        INSERT INTO sys_permission (code, module, action, name)
        VALUES ('report:view', 'report', 'view', '运营周报查看'),
               ('report:generate', 'report', 'generate', '运营周报生成')
        ON DUPLICATE KEY UPDATE name = VALUES(name)
        """
    )
    # 授权：主管 + 管理员（一线/二线不给，周报含组间错分归因）
    op.execute(
        """
        INSERT INTO sys_role_permission (role_id, permission_id)
        SELECT r.id, p.id
        FROM sys_role r
        JOIN sys_permission p ON p.code IN ('report:view', 'report:generate')
        WHERE r.code IN ('admin', 'supervisor')
          AND NOT EXISTS (
              SELECT 1 FROM sys_role_permission rp
              WHERE rp.role_id = r.id AND rp.permission_id = p.id
          )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE rp FROM sys_role_permission rp
        JOIN sys_permission p ON p.id = rp.permission_id
        WHERE p.code IN ('report:view', 'report:generate')
        """
    )
    op.execute(
        "DELETE FROM sys_permission WHERE code IN ('report:view', 'report:generate')"
    )
    op.drop_index("ix_biz_weekly_report_days_time", table_name="biz_weekly_report")
    op.drop_table("biz_weekly_report")
