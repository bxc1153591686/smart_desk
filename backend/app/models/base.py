"""SQLAlchemy 2.0 声明式基类与公共字段（db_schema.md「通用字段约定」）。

三个刻意的约定：
1. 字段名用 create_at / update_at（不是 created_at），与 db_schema.md 逐字对齐——
   规范是契约，代码迁就规范，不是为了"看起来更标准"去改规范。
2. 布尔用 TINYINT(1) 而不是 MySQL BOOLEAN：MySQL 的 BOOLEAN 就是 TINYINT(1) 别名，
   显式写清楚，避免有人以为是真布尔类型。
3. 不建外键（db_schema.md 末条）：内网单库单表最多 12.6 万行，外键带来的级联锁
   与迁移顺序成本大于收益；关联完整性由 Service 层 + 唯一索引保证。
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, MetaData, SmallInteger, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# 统一约束命名：让 Alembic 生成的迁移可读，也让"找不到索引名"这种排查少一半
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    create_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), comment="创建时间"
    )
    update_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )


class SoftDeleteMixin:
    is_deleted: Mapped[int] = mapped_column(
        SmallInteger, default=0, server_default="0", comment="软删除：0 正常 1 已删"
    )


class PkMixin:
    # 显式写 BigInteger：MySQL 的 INTEGER 上限 21 亿，工单事件与日志表在高频写入下
    # 不是不可能撞线；统一 BIGINT 也让所有表的主键类型一致，避免后续关联时类型不匹配。
    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True, comment="主键"
    )
