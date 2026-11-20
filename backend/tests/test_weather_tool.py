"""第三方只读 API 工具（园区天气）的契约测试。

这个工具的价值不在"能查天气"，而在"出网失败时不装成功"：
外部 API 超时 / 报错 / 结构变了，工具必须返回 ok=False 并说明"本次没有天气信息"，
否则模型会拿一条凭空的天气去建议改约。这类降级只有测试能钉住。
"""

import httpx

from app.agents import tools as tool_box
from app.core.deps import CurrentUser


def _user(perms: set[str] | None = None) -> CurrentUser:
    return CurrentUser(
        id=1,
        username="u1",
        name="测试员",
        role_code="frontline",
        perms=frozenset(perms or {"ticket:query"}),
    )


def _payload(campus_index: int = 0) -> dict:
    """模拟 Open-Meteo 单个坐标的返回体。"""
    return {
        "current": {
            "temperature_2m": 24.5,
            "precipitation": 0.0,
            "weather_code": 61,
            "wind_speed_10m": 9.3,
        },
        "daily": {
            "temperature_2m_max": [28.0],
            "temperature_2m_min": [19.0],
            "precipitation_probability_max": [70],
        },
    }


class TestWeatherParsing:
    async def test_single_campus_success(self, monkeypatch):
        async def fake_api(_params):
            return _payload()

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query",
            {"campus": "总部园区", "reason": "硬件组需上门，先看天气"},
            agent_id="dispatch",
            user=_user(),
            db=None,
        )
        assert res.ok is True
        # 天气码 61 必须翻成"小雨"，不能把数字直接丢给模型
        assert "小雨" in res.summary
        assert "总部园区" in res.summary
        assert "28.0" in res.summary and "19.0" in res.summary
        # 降水概率 70% 触发带雨具提示（规则在代码里，不让模型自由发挥）
        assert "雨具" in res.summary
        assert res.data["source"] == "open-meteo"
        assert res.data["items"][0]["campus_code"] == "HQ"

    async def test_omitted_campus_queries_all(self, monkeypatch):
        async def fake_api(params):
            # 多坐标时 Open-Meteo 返回数组，条数必须与请求一致
            assert len(params["latitude"].split(",")) == 3
            return [_payload(), _payload(), _payload()]

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query", {"reason": "查三个园区"}, agent_id="dispatch", user=_user(), db=None
        )
        assert res.ok is True
        assert len(res.data["items"]) == 3
        for name in ("总部园区", "东区园区", "西区园区"):
            assert name in res.summary

    async def test_high_temperature_advice(self, monkeypatch):
        async def fake_api(_params):
            body = _payload()
            body["daily"]["temperature_2m_max"] = [36.0]
            body["daily"]["precipitation_probability_max"] = [10]
            return body

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query",
            {"campus": "总部园区", "reason": "高温"},
            agent_id="dispatch",
            user=_user(),
            db=None,
        )
        assert "防暑" in res.summary


class TestWeatherDegradation:
    async def test_timeout_reports_unavailable(self, monkeypatch):
        async def fake_api(_params):
            raise httpx.TimeoutException("read timeout")

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query", {"reason": "out"}, agent_id="dispatch", user=_user(), db=None
        )
        assert res.ok is False
        assert "外部天气服务不可用" in (res.error or "")
        # 必须明确禁止推测：否则模型会自己编一条天气继续写
        assert "不要推测" in (res.error or "")

    async def test_http_error_reports_unavailable(self, monkeypatch):
        request = httpx.Request("GET", "https://api.open-meteo.com/v1/forecast")
        response = httpx.Response(503, request=request)

        async def fake_api(_params):
            raise httpx.HTTPStatusError("boom", request=request, response=response)

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query", {"reason": "out"}, agent_id="dispatch", user=_user(), db=None
        )
        assert res.ok is False
        assert "503" in (res.error or "")

    async def test_row_count_mismatch_degrades(self, monkeypatch):
        """返回条数对不上时报不可用，不能把东区的天气贴到西区头上。"""

        async def fake_api(_params):
            return [_payload()]

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query", {"reason": "out"}, agent_id="dispatch", user=_user(), db=None
        )
        assert res.ok is False
        assert "条数" in (res.error or "")

    async def test_unknown_campus_not_guessed(self, monkeypatch):
        async def fake_api(_params):  # 不该被调用
            raise AssertionError("未知园区不应发起外部请求")

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query",
            {"campus": "南区园区", "reason": "x"},
            agent_id="dispatch",
            user=_user(),
            db=None,
        )
        assert res.ok is False
        assert "未知园区" in (res.error or "")


class TestWeatherContract:
    async def test_bound_to_dispatch_only(self):
        assert "weather_query" in tool_box.AGENT_TOOLS["dispatch"]
        res = await tool_box.call_tool(
            "weather_query", {"reason": "x"}, agent_id="weekly", user=_user(), db=None
        )
        assert res.ok is False
        assert "未绑定" in (res.error or "")

    async def test_permission_enforced(self, monkeypatch):
        async def fake_api(_params):
            raise AssertionError("缺权限不应发起外部请求")

        monkeypatch.setattr(tool_box, "_weather_api", fake_api)
        res = await tool_box.call_tool(
            "weather_query",
            {"reason": "x"},
            agent_id="dispatch",
            user=_user(perms={"kb:chat"}),
            db=None,
        )
        assert res.ok is False
        assert "ticket:query" in (res.error or "")

    async def test_declared_readonly_inproc(self):
        spec = tool_box.TOOLS["weather_query"]
        assert spec.readonly is True  # 只读：不写库、不改工单
        assert spec.deploy == "inproc"
        assert spec.to_dict()["deploy_label"] == "进程内"
