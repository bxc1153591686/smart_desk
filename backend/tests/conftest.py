"""测试基座：ASGI 直连（不起真实端口），不依赖 MySQL 即可跑无 DB 的用例。

为什么用 ASGITransport 而不是 TestClient：
项目全部 async，TestClient 会另起线程跑事件循环，异步 fixture 与连接池容易串；
ASGITransport 在同一事件循环内直连 app，行为与线上 uvicorn 一致。

为什么强制关掉 LangSmith：
`.env` 在开发机上通常是开着 tracing 的（跑通后就不会再关），测试若跟着真实配置走，
每建一个 AgentTrace 就往真实项目里写一条 trace——污染线上观测数据，也让"未接入时
不生成假 run id"这条用例随环境漂移。这里统一切成离线，需要测在线分支的用例自己
用 monkeypatch 打开。
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def _offline_langsmith():
    saved = (settings.langsmith_tracing, settings.langsmith_api_key)
    settings.langsmith_tracing = False
    settings.langsmith_api_key = ""
    yield
    settings.langsmith_tracing, settings.langsmith_api_key = saved


@pytest.fixture
async def client() -> AsyncClient:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
