"""报单人验收归属回归（B 方案核心安全约束）。

背景：判定权从"二线自检"移到"报单人验收"。confirm 是唯一的判定入口，
必须保证：
1. 只有工单 reporter_id == 当前用户的人能确认；
2. 连管理员也不能代判——判定权属于报单人本人，不是管理权；
3. 状态必须是 pending_confirm，二线回复后直接到这里，没有"待复核"中间态。

这些是"谁判有效"这个问题的答案在代码里的落点，越权一旦打开，
整个 B 方案就退化回"服务方自己盖章"。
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
async def test_admin_cannot_confirm_for_reporter() -> None:
    """管理员也不能代报单人验收——判定权属于报单人本人。"""
    service = _service_with(_ticket(reporter_id=68))
    with pytest.raises(BizException) as exc:
        await service.confirm(
            1,
            EffectivenessIn(effective=True),
            _user(user_id=1, role_code="admin"),
            None,
        )
    assert exc.value.code == ErrorCode.FORBIDDEN
    assert "管理员" in exc.value.msg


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
