"""grant faq manage to supervisor

主管负责 FAQ 候选复核，复核时也要能直接修正/下架已生效条目。
种子矩阵已把 faq:manage 加给 supervisor；这个迁移负责更新已有库，
避免"重建库有权限、正在跑的库没权限"。

Revision ID: 14b57543affb
Revises: 12317155899d
Create Date: 2026-11-21 11:05:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "14b57543affb"
down_revision: str | Sequence[str] | None = "12317155899d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """给服务台主管补 faq:manage（幂等，重复执行不会插重复行）。"""
    op.execute(
        """
        INSERT INTO sys_role_permission (role_id, permission_id)
        SELECT r.id, p.id
        FROM sys_role r
        JOIN sys_permission p ON p.code = 'faq:manage'
        WHERE r.code = 'supervisor'
          AND NOT EXISTS (
              SELECT 1 FROM sys_role_permission rp
              WHERE rp.role_id = r.id AND rp.permission_id = p.id
          )
        """
    )


def downgrade() -> None:
    """撤回主管的 faq:manage 授权。"""
    op.execute(
        """
        DELETE rp FROM sys_role_permission rp
        JOIN sys_role r ON r.id = rp.role_id
        JOIN sys_permission p ON p.id = rp.permission_id
        WHERE r.code = 'supervisor' AND p.code = 'faq:manage'
        """
    )
