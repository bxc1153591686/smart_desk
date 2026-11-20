"""报修验收归属回归（B 方案安全约束）。

验收是唯一判定入口，权限规则（2026-11-19 调整后）：
1. 报单人只能验收自己提的单（reporter_id == 当前用户）；
2. 管理员功能最全，可验收任意单，但事件里必须同时记录报单人与验收人，
   代验时标记 verified_by_admin，便于事后追溯；
3. 状态必须是 pending_confirm，二线回复后直接到这里，没有"待复核"中间态。

越权一旦打开（普通报单人能验别人的单），验收就没有意义了；
管理员代验是产品决策，但审计字段是它的底线。
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.schemas.ticket import EffectivenessIn
from app.services.ticket_service import TicketService


def _user(*, user_id: int, role_code: str) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        username=role_code,
        name=role_code,
        role_code=role_code,
        perms=frozenset({"ticket:confirm"}),
        expert_group=None,
    )


def _ticket(*, reporter_id: int = 68, status: str = "pending_confirm") -> SimpleNamespace:
    return SimpleNamespace(
        id=1,
        ticket_no="TS-20261118-0901",
        title="打印机无法连接",
        status=status,
        reporter_id=reporter_id,
        assignee_id=5,
        group_code="desk",
    )


def _service_with(ticket: SimpleNamespace) -> TicketService:
    service = TicketService(None)
    # _require 是 async，用 AsyncMock 返回工单桩；越权/非法态在调用它之后即抛，
    # 不会走到 _to_out / commit，所以 db=None 无妨。
    service._require = AsyncMock(return_value=ticket)  # type: ignore[method-assign]
    return service


@pytest.mark.asyncio
async def test_other_reporter_cannot_confirm() -> None:
    """李娜（reporter02）不能验收张敏（reporter，id=68）的单。"""
    service = _service_with(_ticket(reporter_id=68))
    with pytest.raises(BizException) as exc:
        await service.confirm(
            1,
            EffectivenessIn(effective=True),
            _user(user_id=69, role_code="reporter"),
            None,
        )
    assert exc.value.code == ErrorCode.FORBIDDEN


@pytest.mark.asyncio
async def test_admin_can_confirm_for_reporter_with_audit() -> None:
    """管理员可代任意报单人验收，审计里必须留下报单人+验收人+代验标记。"""
    ticket = _ticket(reporter_id=68)
    service = TicketService(SimpleNamespace(commit=AsyncMock()))  # type: ignore[arg-type]
    service._require = AsyncMock(return_value=ticket)  # type: ignore[method-assign]
    service._names = AsyncMock(return_value={68: "张敏"})  # type: ignore[method-assign]
    service._group_map = AsyncMock(return_value={})  # type: ignore[method-assign]
    service._to_out = lambda *a, **k: SimpleNamespace(id=ticket.id)  # type: ignore[method-assign]
    service.repo = SimpleNamespace(add_event=lambda e: captured_events.append(e))  # type: ignore[method-assign]
    captured_events: list = []
    captured: dict = {}
    from app.services.ticket_service import op_log_service
    op_log_service.record = AsyncMock(side_effect=lambda db, user, **kw: captured.update(kw))

    admin = _user(user_id=1, role_code="admin")
    await service.confirm(1, EffectivenessIn(effective=True), admin, None)

    # 管理代验能推进到关单
    assert ticket.status == "closed"
    # 事件流里留下审计：报单人张敏、验收人 admin、标记代验
    event_payload = captured_events[0].payload
    assert event_payload["reporter_name"] == "张敏"
    assert event_payload["verifier_name"] == "admin"
    assert event_payload["verified_by_admin"] is True
    # 操作日志也带同样审计
    assert captured["detail"]["reporter_id"] == 68
    assert captured["detail"]["verified_by_admin"] is True


@pytest.mark.asyncio
async def test_confirm_rejects_wrong_status() -> None:
    """只有待确认状态能验收：已分派/已关闭的单不能被拉回来重新判定。"""
    service = _service_with(_ticket(reporter_id=68, status="assigned"))
    with pytest.raises(BizException) as exc:
        await service.confirm(
            1,
            EffectivenessIn(effective=True),
            _user(user_id=68, role_code="reporter"),
            None,
        )
    assert exc.value.code == ErrorCode.TICKET_STATUS_ILLEGAL


@pytest.mark.asyncio
async def test_confirm_requires_reason_when_ineffective() -> None:
    """反馈未解决必须写原因，否则退回的处理人不知道改什么。"""
    service = _service_with(_ticket(reporter_id=68))
    with pytest.raises(BizException) as exc:
        await service.confirm(
            1,
            EffectivenessIn(effective=False, reason="   "),
            _user(user_id=68, role_code="reporter"),
            None,
        )
    assert exc.value.code == ErrorCode.PARAM_INVALID
