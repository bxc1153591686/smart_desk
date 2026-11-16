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

import os
import shutil
import tempfile

import pytest
from httpx import ASGITransport, AsyncClient

# ---------------------------------------------------------------- 测试环境隔离
# 必须在导入 app（进而创建 settings 单例与数据库 engine）之前设定：
# pydantic-settings 中环境变量优先于 .env 文件，setdefault 不会覆盖外部显式指定值。
# 目的：即使将来新增了会访问 API/DB 的测试，也只会打到测试库与临时目录，不会污染开发数据。
# 注意：不能把 APP_ENV 全局设为 "test"——test_embedder 断言 app_env != "test"，
# stub 由各用例自行 monkeypatch 开启；这里只隔离"副作用落点"。
_TEST_TMP = tempfile.mkdtemp(prefix="smartdesk-pytest-")
os.environ.setdefault(
    "DATABASE_URL", "mysql+aiomysql://test:test@127.0.0.1:3306/smartdesk_test?charset=utf8mb4"
)
os.environ.setdefault("CHROMA_PERSIST_DIR", os.path.join(_TEST_TMP, "chroma"))
os.environ.setdefault("KB_UPLOAD_DIR", os.path.join(_TEST_TMP, "kb"))

from app.core.config import settings  # noqa: E402 —— 依赖上面的环境隔离先执行
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _cleanup_test_dirs():
    yield
    shutil.rmtree(_TEST_TMP, ignore_errors=True)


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
