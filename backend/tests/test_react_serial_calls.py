"""ReAct 循环的串行策略测试。

一次只执行一个工具调用是**设计选择**（trace 才好读、额度才可控），但它带来一个真风险：
被丢掉的那个调用如果措辞含糊，模型会以为"它在排队等结果"，甚至直接把它当已查到——
实测出现过凭空编出 4 条历史工单和一位处理人。这组测试钉住两件事：
① 一轮只执行第一个调用；② 被丢掉的调用必须明确写"没有任何结果、不得编造"。
"""

from app.agents import tools as tool_box
from app.agents.runtime import AgentRuntime
from app.core.deps import CurrentUser
from app.rag.llm import LlmToolReply, ToolCall


def _user() -> CurrentUser:
    return CurrentUser(
        id=1,
        username="u1",
        name="测试员",
        role_code="frontline",
        perms=frozenset({"ticket:query", "kb:chat"}),
    )


def _reply(content: str, calls: list[ToolCall] | None = None) -> LlmToolReply:
    return LlmToolReply(
        content=content,
        tool_calls=calls or [],
        model="fake",
        provider="fake",
        token_in=1,
        token_out=1,
        cost_ms=1,
    )


class _RecordingLlm:
    """按预设顺序返回；同时记录每轮收到的 messages，供断言检查回注内容。"""

    def __init__(self, replies: list[LlmToolReply]) -> None:
        self._replies = list(replies)
        self.seen: list[list[dict]] = []

    async def chat_with_tools(self, messages, tools, *, model=None, temperature=None):
        self.seen.append([dict(m) for m in messages])
        return self._replies.pop(0)

    async def chat(self, messages, **kwargs):  # pragma: no cover - react 不该走到这里
        raise AssertionError("ReAct 循环不应调用 chat()")


class TestSerialToolCalls:
    async def test_only_first_call_executed_rest_marked(self, monkeypatch):
        async def fake_weather(_params):
            return {
                "current": {"temperature_2m": 20.0, "weather_code": 0, "wind_speed_10m": 3.0},
                "daily": {
                    "temperature_2m_max": [25.0],
                    "temperature_2m_min": [15.0],
                    "precipitation_probability_max": [0],
                },
            }

        monkeypatch.setattr(tool_box, "_weather_api", fake_weather)
        fake = _RecordingLlm(
            [
                _reply(
                    "",
                    [
                        ToolCall(id="c1", name="weather_query", arguments={"reason": "上门单"}),
                        ToolCall(
                            id="c2",
                            name="ticket_query",
                            arguments={"keyword": "打印机", "reason": "查历史"},
                        ),
                    ],
                ),
                _reply("推荐硬件设备组。"),
            ]
        )
        runtime = AgentRuntime(db=None, user=_user())
        runtime.llm = fake

        result = await runtime.run("dispatch", "打印机卡纸，需要上门换搓纸轮")

        assert result.answer == "推荐硬件设备组。"
        # 一轮只执行一个：tool_calls 计数为 1，且只有 weather_query 的 span
        assert result.tool_calls == 1
        tool_spans = [s.name for s in result.trace.spans if s.name.startswith("tool:")]
        assert tool_spans == ["tool:weather_query"]

        # 第二轮上下文里必须出现"未执行 + 不得编造"的 tool 消息
        second_round = fake.seen[1]
        dropped = [m for m in second_round if m.get("role") == "tool" and "未执行" in m["content"]]
        assert len(dropped) == 1
        assert "没有任何结果" in dropped[0]["content"]
        assert "不得编造" in dropped[0]["content"]
        assert dropped[0]["tool_call_id"] == "c2"

    async def test_single_call_executes_normally(self, monkeypatch):
        async def fake_weather(_params):
            return {
                "current": {"temperature_2m": 20.0, "weather_code": 61, "wind_speed_10m": 3.0},
                "daily": {
                    "temperature_2m_max": [22.0],
                    "temperature_2m_min": [16.0],
                    "precipitation_probability_max": [80],
                },
            }

        monkeypatch.setattr(tool_box, "_weather_api", fake_weather)
        fake = _RecordingLlm(
            [
                _reply(
                    "",
                    [
                        ToolCall(
                            id="c1",
                            name="weather_query",
                            arguments={"campus": "总部园区", "reason": "上门"},
                        )
                    ],
                ),
                _reply("带雨具。"),
            ]
        )
        runtime = AgentRuntime(db=None, user=_user())
        runtime.llm = fake

        result = await runtime.run("dispatch", "硬件组上门换搓纸轮")

        assert result.result_status == "success"
        assert result.tool_calls == 1
        # 观察里要能看到真实天气结论，模型不必自己猜
        observation = [
            m for m in fake.seen[1] if m.get("role") == "tool" and m.get("tool_call_id") == "c1"
        ]
        assert observation and "雨具" in observation[0]["content"]
