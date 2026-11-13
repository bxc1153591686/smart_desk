"""API v1 路由聚合：各模块 router 在此 include，统一前缀由 main.py 挂载。

约定：模块文件只写 APIRouter，不写 app；禁止在此文件里写业务逻辑。
"""

from fastapi import APIRouter

api_router = APIRouter()

# 后续阶段在此挂载：
# from app.api.v1 import auth, users, tickets, faq, kb, chat, agents, eval, model_config, system
