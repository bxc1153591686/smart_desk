"""Alembic 迁移环境：异步引擎 + 应用统一 Base。

与模板默认实现的三处差别（都有原因）：
1. 连接串不写在 alembic.ini：.env 是唯一配置源，避免"改了一处忘了另一处"；
   同时 .ini 进仓库、口令进 .env，防止把数据库口令提交上去。
2. 用 async_engine_from_config：本项目全异步驱动 aiomysql，同步 URL 会连不上或不一致。
3. compare_type=True：字段类型变更也纳入 autogenerate，否则 varchar(50)→varchar(200)
   这种改动不会出现在迁移脚本里，线上会悄悄对不上。
"""

import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# 让 `uv run alembic` 在 backend/ 或仓库根执行都能 import app.*
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.models import Base  # noqa: E402  必须导入，否则 metadata 为空、迁移生成空 diff

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 口令与端点只在运行时注入，不落 alembic.ini
config.set_main_option("sqlalchemy.url", settings.async_database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL 文本（交付时用来人工复核建表语句）。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
