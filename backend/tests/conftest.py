"""测试基座：ASGI 直连（不起真实端口），不依赖 MySQL 即可跑无 DB 的用例。

为什么用 ASGITransport 而不是 TestClient：
项目全部 async，TestClient 会另起线程跑事件循环，异步 fixture 与连接池容易串；
ASGITransport 在同一事件循环内直连 app，行为与线上 uvicorn 一致。
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.fixture
async def client() -> AsyncClient:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
