"""依赖注入：数据库引擎/会话（get_db），后续阶段在此追加 get_current_user / require_permission。

事务边界约定（技术规范）：
- Repository 只做语句构造，不 commit；
- Service 负责 commit，一次业务操作一个事务；
- get_db 只负责"出异常就回滚 + 关连接"，不替业务提交。
"""

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

# pool_pre_ping：MySQL 8 默认 8 小时断连，不 ping 会拿到已失效连接报 2006
# pool_recycle：与 wait_timeout 对齐，避免长连接被服务端单方面断开
# echo 用独立开关而不是跟 debug 绑：SQL 全量日志会淹没业务日志，演示时更难看出请求链路
engine = create_async_engine(
    settings.async_database_url,
    echo=settings.sql_echo,
    pool_pre_ping=True,
    pool_recycle=3600,
    pool_size=10,
    max_overflow=20,
)

SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,  # 提交后仍能读对象属性，否则 Out 模型序列化会触发懒加载
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


DbSession = Annotated[AsyncSession, Depends(get_db)]
