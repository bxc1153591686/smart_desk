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
from sqlalchemy import text

from app.api.v1 import api_router
from app.core.config import settings, validate_required_settings
from app.core.deps import engine
from app.core.exceptions import BizException, ErrorCode, register_exception_handlers
from app.core.response import ApiResponse
from app.utils.logger import setup_logging

logger = logging.getLogger("smartdesk.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging("DEBUG" if settings.debug else "INFO")
    # 启动自检：缺数据库口令/模型 key 时直接给出清晰报错，不再"带病启动"却对外报就绪。
    # ASGITransport 直连（测试）不触发 lifespan，因此不会影响离线用例。
    problems = validate_required_settings()
    if problems:
        raise RuntimeError("关键配置缺失，拒绝启动：\n  - " + "\n  - ".join(problems))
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

    @app.get("/health", tags=["system"], summary="健康检查（轻量）")
    async def health() -> ApiResponse[dict]:
        """不查库的轻量存活探针：测试与容器 liveness 用它，不依赖数据库。"""
        return ApiResponse.ok({"status": "up", "env": settings.app_env})

    @app.get("/health/ready", tags=["system"], summary="就绪检查（含数据库 SELECT 1）")
    async def health_ready() -> ApiResponse[dict]:
        """真正的就绪探针：连库执行 SELECT 1，确认业务可用才返回 200。

        与 /health 分开的原因：liveness 不该被数据库抖动拖垮，而 start.ps1
        的"全部就绪"必须建立在业务可用之上——只探 /docs 会把"起来了但连不上库"
        误判成就绪。
        """
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001 —— 任何连库失败都算未就绪
            raise BizException(
                ErrorCode.INTERNAL_ERROR, f"数据库不可用：{type(exc).__name__}", 503
            ) from exc
        return ApiResponse.ok({"status": "ready", "env": settings.app_env, "db": "ok"})

    return app


app = create_app()
