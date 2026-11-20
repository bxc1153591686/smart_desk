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
        assert names == ["ticket_query", "rag_search", "ticket_batch_group", "weather_query"]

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

    def test_trace_url_requires_project_url(self, monkeypatch):
        """没配任何项目地址就先给 run id，不拼链接。

        必须显式清空：开发机的 `.env` 通常已经配了 org/project id，直接断言会让这条
        用例随机器环境漂移（本机通过、CI 失败，或者反过来）。
        """
        from app.core.config import settings

        monkeypatch.setattr(settings, "langsmith_project_url", "")
        monkeypatch.setattr(settings, "langsmith_org_id", "")
        monkeypatch.setattr(settings, "langsmith_project_id", "")
        assert trace_url(None) is None
        assert trace_url("abc") is None

    def test_trace_url_built_from_ids(self, monkeypatch):
        """只配 org-id + project-id 也要能拼出深链，别逼用户去抄整条 URL。"""
        from app.core.config import settings

        monkeypatch.setattr(settings, "langsmith_project_url", "")
        monkeypatch.setattr(settings, "langsmith_org_id", "org-1")
        monkeypatch.setattr(settings, "langsmith_project_id", "proj-1")
        monkeypatch.setattr(settings, "langsmith_web_url", "https://apac.smith.langchain.com")
        assert trace_url("run-1") == (
            "https://apac.smith.langchain.com/o/org-1/projects/p/proj-1/r/run-1"
        )

    def test_trace_url_needs_both_ids(self, monkeypatch):
        """缺一段 id 就点不开，宁可不给链接也不给 404 链接。"""
        from app.core.config import settings

        monkeypatch.setattr(settings, "langsmith_project_url", "")
        monkeypatch.setattr(settings, "langsmith_org_id", "org-1")
        monkeypatch.setattr(settings, "langsmith_project_id", "")
        assert trace_url("run-1") is None

    def test_explicit_project_url_wins(self, monkeypatch):
        from app.core.config import settings

        monkeypatch.setattr(settings, "langsmith_project_url", "https://x/o/a/projects/p/b/")
        monkeypatch.setattr(settings, "langsmith_org_id", "org-1")
        monkeypatch.setattr(settings, "langsmith_project_id", "proj-1")
        assert trace_url("run-1") == "https://x/o/a/projects/p/b/r/run-1"

    def test_client_bound_to_configured_endpoint(self, monkeypatch):
        """回归测试：SDK 只认环境变量，`.env` 不进 os.environ 时它会退回美国端点→401。

        这里拦住"少传 api_url"这种改法——它不会报错，只会让 trace 静默发到别的区域。
        """
        from app.agents import tracing as tracing_mod
        from app.core.config import settings

        seen: dict[str, str] = {}

        class _Spy:
            def __init__(self, **kwargs):
                seen.update(kwargs)

        monkeypatch.setattr(settings, "langsmith_endpoint", "https://apac.example.com")
        monkeypatch.setattr(settings, "langsmith_api_key", "k-1")
        monkeypatch.setattr("langsmith.Client", _Spy)
        monkeypatch.setattr(tracing_mod, "_client", None)
        try:
            tracing_mod.get_client()
        finally:
            monkeypatch.setattr(tracing_mod, "_client", None)
        assert seen == {"api_url": "https://apac.example.com", "api_key": "k-1"}

    def test_finish_uses_update_run(self, monkeypatch):
        """回归测试：收尾必须走 update_run，不能靠再 post 一次。

        `post()` 是 create_run，同一个 id 建两次时服务端不保证补上 end_time——实测约一半
        的 trace 根节点永远 pending。这条用例把"改回 post"钉死在测试里。
        """
        from app.agents import tracing as tracing_mod
        from app.core.config import settings

        called: dict = {}

        class _FakeRoot:
            id = "run-1"

            def __init__(self, **_kwargs):
                pass

            def post(self):
                called["post"] = called.get("post", 0) + 1

            def create_child(self, **_kwargs):
                return None

            def end(self, **kwargs):
                called["end"] = kwargs

        class _FakeClient:
            def update_run(self, run_id, **kwargs):
                called["update_run"] = (run_id, kwargs)

        monkeypatch.setattr(settings, "langsmith_tracing", True)
        monkeypatch.setattr(settings, "langsmith_api_key", "k-1")
        monkeypatch.setattr("langsmith.run_trees.RunTree", _FakeRoot)
        monkeypatch.setattr(tracing_mod, "get_client", lambda: _FakeClient())

        trace = AgentTrace(agent_id="dispatch", question="q")
        assert trace.online is True
        trace.finish(outputs={"ok": 1})

        run_id, kwargs = called["update_run"]
        assert run_id == "run-1"
        assert kwargs["outputs"] == {"ok": 1}
        assert kwargs["end_time"] is not None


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
