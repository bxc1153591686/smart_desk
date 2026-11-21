"""API v1 路由聚合：各模块 router 在此 include，统一前缀由 main.py 挂载。

约定：模块文件只写 APIRouter，不写 app；禁止在此文件里写业务逻辑。
"""

from fastapi import APIRouter

from app.api.v1 import (
    agents,
    auth,
    chat,
    eval,
    faq,
    kb,
    models,
    reports,
    system,
    tickets,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(system.router)
api_router.include_router(tickets.router)
api_router.include_router(faq.router)
api_router.include_router(kb.router)
api_router.include_router(chat.router)
api_router.include_router(eval.router)
api_router.include_router(models.router)
api_router.include_router(agents.router)
api_router.include_router(reports.router)
