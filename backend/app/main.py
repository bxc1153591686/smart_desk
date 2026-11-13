"""应用入口：lifespan 管理引擎生命周期，注册 CORS、异常处理与 v1 路由。

为什么引擎在 deps.py 里创建、在 lifespan 里 dispose：
- 创建时不连库（create_async_engine 是惰性的），所以导入期不会因为 MySQL 没起而崩溃；
- 关闭时必须 dispose，否则 uvicorn --reload 反复重启会累积连接，MySQL 端可见
  连接数持续上涨。
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router
from app.core.config import settings
from app.core.deps import engine
from app.core.exceptions import register_exception_handlers
from app.core.response import ApiResponse
from app.utils.logger import setup_logging

logger = logging.getLogger("smartdesk.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging("DEBUG" if settings.debug else "INFO")
    logger.info("启动 %s | env=%s", settings.app_name, settings.app_env)
    yield
    await engine.dispose()
    logger.info("已释放数据库连接池")


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="IT 服务台智能体平台后端（阶段一：传统业务）",
        lifespan=lifespan,
    )

    # 精确列出前端地址：生产环境带凭证时 allow_origins=["*"] 会直接失效（浏览器拒绝）
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)

    @app.get("/health", tags=["system"], summary="健康检查")
    async def health() -> ApiResponse[dict]:
        """不查库的轻量探针：容器健康检查与本地起服务自验都用它。"""
        return ApiResponse.ok({"status": "up", "env": settings.app_env})

    return app


app = create_app()
