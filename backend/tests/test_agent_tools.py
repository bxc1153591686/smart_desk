"""工具契约与追踪骨架的测试。

这些是"错了现场不一定看得出来"的约束：少校验一次权限就是越权，少校验 reason
就是 trace 里查不出动机，写工具真落了库就是"智能体自动改数据"。用测试钉住。
"""

import pytest

from app.agents import tools as tool_box
from app.agents.runtime import _clean, _parse_json_obj
from app.agents.tracing import AgentTrace, trace_url
from app.core.deps import CurrentUser


def _user(role: str = "frontline", perms: set[str] | None = None) -> CurrentUser:
    return CurrentUser(
        id=1,
        username="u1",
        name="测试员",
        role_code=role,
        perms=frozenset(perms or {"kb:chat", "ticket:query", "faq:propose"}),
    )


class TestToolContract:
    async def test_unknown_tool_rejected(self):
        res = await tool_box.call_tool("nope", {}, agent_id="dispatch", user=_user(), db=None)
        assert res.ok is False
        assert "未注册" in (res.error or "")

    async def test_tool_not_bound_to_agent(self):
        res = await tool_box.call_tool(
            "rag_search", {"query": "vpn", "reason": "x"}, agent_id="router", user=_user(), db=None
        )
        assert res.ok is False
        assert "未绑定" in (res.error or "")

    async def test_missing_permission(self):
        res = await tool_box.call_tool(
            "rag_search",
            {"query": "vpn", "reason": "x"},
            agent_id="dispatch",
            user=_user(perms={"ticket:query"}),
            db=None,
        )
        assert res.ok is False
        assert "kb:chat" in (res.error or "")

    async def test_missing_reason_is_explicit(self):
        """reason 缺失要说"缺少 reason"，不能和其他参数缺失混为一谈。"""
        res = await tool_box.call_tool(
            "rag_search", {"query": "vpn"}, agent_id="dispatch", user=_user(), db=None
        )
        assert res.ok is False
        assert "reason" in (res.error or "")

    async def test_missing_required_param(self):
        res = await tool_box.call_tool(
            "rag_search", {"reason": "查资料"}, agent_id="dispatch", user=_user(), db=None
        )
        assert res.ok is False
        assert "query" in (res.error or "")

    async def test_broken_json_args(self):
        res = await tool_box.call_tool(
            "rag_search",
            {"_raw": '{"query": "vpn",'},
            agent_id="dispatch",
            user=_user(),
            db=None,
        )
        assert res.ok is False
        assert "JSON" in (res.error or "")

    async def test_write_tool_returns_draft_without_confirm(self):
        """写工具只产草稿：need_confirm=True，且不碰数据库（db=None 也能通过即证明）。"""
        res = await tool_box.call_tool(
            "faq_propose",
            {"title": "打印机脱机但电源正常", "content": "现象…处理…", "reason": "整理 FAQ"},
            agent_id="faq_draft",
            user=_user(),
            db=None,
        )
        assert res.ok is True
        assert res.need_confirm is True
        assert res.data["title"].startswith("打印机")
        assert "复核" in res.data["confirm_hint"]


class TestToolSchemas:
    def test_every_tool_requires_reason(self):
        for spec in tool_box.TOOLS.values():
            schema = spec.schema()["function"]["parameters"]
            assert "reason" in schema["required"], f"{spec.name} 没有强制 reason"

    def test_schemas_only_for_bound_tools(self):
        names = [s["function"]["name"] for s in tool_box.schemas_for("dispatch")]
        assert names == ["ticket_query", "rag_search", "ticket_batch_group"]

    def test_declared_tools_exist_in_registry(self):
        from app.agents.registry import AGENTS

        for agent in AGENTS:
            for tool in agent.tools:
                assert tool in tool_box.TOOLS, f"{agent.agent_id} 声明了不存在的工具 {tool}"


class TestTrace:
    def test_kind_inferred_from_name(self):
        trace = AgentTrace(agent_id="dispatch", question="q")
        with trace.span("tool:rag_search"):
            pass
        with trace.span("llm:step-1"):
            pass
        with trace.span("skill:kb_qa"):
            pass
        kinds = [s.kind for s in trace.spans]
        assert kinds == ["tool", "llm", "skill"]
        assert trace.tool_calls == 1

    def test_offline_has_no_run_id(self):
        """未配置 LangSmith 时不能生成假 run id：查不到的 id 比没有更浪费时间。"""
        trace = AgentTrace(agent_id="rag_qa", question="q")
        assert trace.online is False
        assert trace.run_id is None

    def test_trace_url_requires_project_url(self):
        assert trace_url(None) is None
        assert trace_url("abc") is None  # 没配项目地址就不拼链接


class TestClean:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("/n 从结论开始", "从结论开始"),
            ("/n/n重复", "重复"),
            ("\\n 反斜杠残留", "反斜杠残留"),
            ("\u200b/n 零宽前缀", "零宽前缀"),
            ("正文里的 /n 不能动", "正文里的 /n 不能动"),
        ],
    )
    def test_strip_leading_noise(self, raw, expected):
        assert _clean(raw) == expected


class TestRouterJson:
    def test_parse_with_fence(self):
        obj = _parse_json_obj('```json\n{"skill":"kb_qa","confidence":0.9}\n```')
        assert obj == {"skill": "kb_qa", "confidence": 0.9}

    def test_parse_with_leading_text(self):
        obj = _parse_json_obj('我判断为 {"skill":"weekly_report","confidence":0.8} 因为…')
        assert obj["skill"] == "weekly_report"

    def test_invalid_json(self):
        assert _parse_json_obj("不是 JSON") is None
