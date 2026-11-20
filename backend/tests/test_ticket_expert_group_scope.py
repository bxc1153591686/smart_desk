"""二线按负责类别隔离 + 操作人/处理人语义回归。

背景：五个二线各管一类（expert_group），此前接口层只按 assignee_id 校验，
网络通信专家能直接调接口处理桌面终端的单；effectiveness 甚至没有任何归属
校验。这里锁定两件事：
1. _guard_expert_group：二线只能处理本组工单，跨组一律 403；主管/无组别账号放行；
2. 归属校验用 getattr 读 group_code，兼容只构造了 assignee_id 的旧测试桩；
3. 分派事件的 summary/payload 同时带操作人（派单人）与处理人（被指派人）。
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.schemas.kb import KbSearchHit
from app.schemas.ticket import ReplySuggestionOut
from app.services import ticket_service
from app.services.ticket_service import TicketService


def _user(
    *, user_id: int, role_code: str, expert_group: str | None = None
) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        username=role_code,
        name=role_code,
        role_code=role_code,
        perms=frozenset(),
        expert_group=expert_group,
    )


def test_secondline_cannot_touch_other_group() -> None:
    service = TicketService(None)
    network_expert = _user(user_id=5, role_code="secondline", expert_group="network")

    with pytest.raises(BizException) as exc:
        service._guard_expert_group(
            SimpleNamespace(group_code="desk"), network_expert, "回复"
        )
    assert exc.value.code == ErrorCode.FORBIDDEN
    assert "其他专业组" in exc.value.msg

    # 本组工单放行
    service._guard_expert_group(SimpleNamespace(group_code="network"), network_expert, "回复")


def test_guard_expert_group_allows_non_secondline_and_unbound() -> None:
    service = TicketService(None)
    # 主管有全局处理能力
    service._guard_expert_group(
        SimpleNamespace(group_code="desk"),
        _user(user_id=7, role_code="supervisor", expert_group=None),
        "回填有效性",
    )
    # 未绑定类别的二线历史账号不锁死
    service._guard_expert_group(
        SimpleNamespace(group_code="desk"),
        _user(user_id=8, role_code="secondline", expert_group=None),
        "回填有效性",
    )
    # 旧测试桩没有 group_code 属性，不应抛 AttributeError
    service._guard_expert_group(
        SimpleNamespace(assignee_id=5),
        _user(user_id=5, role_code="secondline", expert_group="network"),
        "回复",
    )


async def test_history_replies_blocked_for_other_group(monkeypatch) -> None:
    """回复弹窗的历史参考也不能越过组别：网络专家看不到桌面终端的历史方案。"""
    service = TicketService(None)

    async def fake_require(ticket_id: int):
        return SimpleNamespace(id=ticket_id, group_code="desk", title="打印机", description="")

    monkeypatch.setattr(service, "_require", fake_require)
    with pytest.raises(BizException) as exc:
        await service.history_replies(
            1, _user(user_id=5, role_code="secondline", expert_group="network")
        )
    assert exc.value.code == ErrorCode.FORBIDDEN


async def test_suggest_reply_uses_kb_faq_and_stays_draft(monkeypatch) -> None:
    """回复建议：检索知识库+FAQ、生成草稿但只返回不落库，且带 trace 链接。"""
    service = TicketService(None)
    ticket = SimpleNamespace(
        id=9,
        ticket_no="TS-20261118-0999",
        title="共享盘权限申请",
        description="需要访问财务共享盘",
        group_code="account",
        assignee_id=3,
    )

    async def fake_require(ticket_id: int):
        return ticket

    hit = KbSearchHit(
        chunk_id=11,
        document_id=7,
        doc_name="账号权限管理规范.pdf",
        chunk_index=2,
        score=0.91,
        content="共享盘权限需主管审批后由 IT 开通",
        citation="账号权限管理规范.pdf #2",
    )
    faq_hit = KbSearchHit(
        chunk_id=-4,
        document_id=-4,
        doc_name="FAQ：如何申请共享盘权限",
        chunk_index=1,
        score=0.88,
        content="提交申请并注明用途，审批通过后开通",
        citation="常见问题",
        matched_by=["faq"],
    )
    kb_out = MagicMock(hits=[hit])

    monkeypatch.setattr(service, "_require", fake_require)
    monkeypatch.setattr(ticket_service.KbService, "search", AsyncMock(return_value=kb_out))
    monkeypatch.setattr(ticket_service, "search_faq", AsyncMock(return_value=[faq_hit]))
    rag = MagicMock(
        answer="已按流程开通共享盘权限 [1]",
        citations=[MagicMock(to_dict=lambda: {"no": 1, "doc_name": hit.doc_name})],
        grounded=True,
        insufficient=False,
        note=None,
    )
    monkeypatch.setattr(ticket_service.pipeline, "answer", AsyncMock(return_value=rag))
    monkeypatch.setattr(ticket_service, "AgentTrace", MagicMock())
    monkeypatch.setattr(ticket_service, "trace_url", lambda run_id: "https://trace.example/run")

    viewer = _user(user_id=3, role_code="secondline", expert_group="account")
    out = await service.suggest_reply(9, viewer)
    assert isinstance(out, ReplySuggestionOut)
    assert out.draft == "已按流程开通共享盘权限 [1]"
    assert out.grounded and not out.insufficient
    assert out.citations[0]["no"] == 1
    assert out.trace_url == "https://trace.example/run"
    # 两个检索源都被调用，FAQ 才会真正进入这次生成
    ticket_service.KbService.search.assert_awaited_once()
    ticket_service.search_faq.assert_awaited_once()


async def test_suggest_reply_degrades_without_blocking(monkeypatch) -> None:
    """生成链路异常时只回空草稿 + 提示，不抛错阻断人工手写。"""
    service = TicketService(None)
    ticket = SimpleNamespace(
        id=10,
        ticket_no="TS-20261118-1000",
        title="打印机",
        description="卡纸",
        group_code="desk",
        assignee_id=4,
    )

    async def fake_require(ticket_id: int):
        return ticket

    monkeypatch.setattr(service, "_require", fake_require)
    monkeypatch.setattr(
        ticket_service.KbService, "search", AsyncMock(side_effect=RuntimeError("模型不可用"))
    )
    monkeypatch.setattr(ticket_service, "AgentTrace", MagicMock())

    viewer = _user(user_id=4, role_code="secondline", expert_group="desk")
    out = await service.suggest_reply(10, viewer)
    assert out.draft == ""
    assert "生成建议失败" in (out.note or "")


async def test_history_replies_uses_final_group_without_event(monkeypatch) -> None:
    """历史参考按工单最终专业组取，且只读——不写 recommend 事件、不改状态。"""
    service = TicketService(None)
    ticket = SimpleNamespace(id=1, group_code="app", title="ERP 报错", description="")
    captured: dict[str, str | None] = {}

    async def fake_require(ticket_id: int):
        return ticket

    async def fake_history(t, rec, group=None):
        captured["group"] = group
        return []

    monkeypatch.setattr(service, "_require", fake_require)
    monkeypatch.setattr(service, "_history", fake_history)
    out = await service.history_replies(1, _user(user_id=7, role_code="supervisor"))
    assert out == []
    assert captured["group"] == "app"  # 用最终组，不是 AI 建议组
