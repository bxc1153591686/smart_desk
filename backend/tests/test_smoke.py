"""S1 脚手架冒烟：服务能起、契约结构正确、未命中路由也走统一响应。

这三条是阶段一的"可运行证据"，后续每阶段回归都要保住（文档一要求前一阶段不回退）。
"""

from httpx import AsyncClient


async def test_health_returns_unified_shape(client: AsyncClient) -> None:
    resp = await client.get("/health")
    body = resp.json()
    assert resp.status_code == 200
    assert body["code"] == 0
    assert body["msg"] == "ok"
    assert body["data"]["status"] == "up"


async def test_unknown_route_uses_unified_shape(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/not-exists")
    body = resp.json()
    assert resp.status_code == 404
    # 关键：FastAPI 默认的 {"detail": ...} 被改写成 {code,msg,data}，
    # 否则前端拦截器会把 404 当成"成功但 data 为空"
    assert set(body) == {"code", "msg", "data"}
    assert body["data"] is None


async def test_method_not_allowed_uses_unified_shape(client: AsyncClient) -> None:
    resp = await client.post("/health")
    assert resp.status_code == 405
    assert resp.json()["code"] == 9405
