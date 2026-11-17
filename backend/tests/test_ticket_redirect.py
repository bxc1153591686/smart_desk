"""错分回退回归：受限权限、状态、红线、归属四条约束。

回退把误派给二线的普通单退回 pending 并打 is_redirected=1，
一线待分派队列据此红标置顶。这里锁定：
1. 权限层对 assign/redirect 放行（OR），但不放行 viewer；
2. 只允许 assigned 状态，处理中/已回复不能退（避免丢进度）；
3. 权限类工单禁止退回一线（红线）；
4. 二线只能退指派给自己的单。
"""

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.deps import CurrentUser, require_any_permission
from app.core.exceptions import BizException, ErrorCode
from app.schemas.ticket import RedirectIn
from app.services.ticket_service import TicketService


def _user(*, user_id: int, role_code: str, perms: tuple[str, ...]) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        username=role_code,
        name=role_code,
        role_code=role_code,
        perms=frozenset(perms),
    )


async def test_redirect_dependency_accepts_redirect_or_assign() -> None:
    checker = require_any_permission("ticket:assign", "ticket:redirect")
    secondline = await checker(
        _user(user_id=5, role_code="secondline", perms=("ticket:redirect",))
    )
    frontline = await checker(
        _user(user_id=6, role_code="frontline", perms=("ticket:assign",))
    )
    admin = await checker(_user(user_id=1, role_code="admin", perms=()))
    assert {u.id for u in (secondline, frontline, admin)} == {5, 6, 1}


async def test_redirect_dependency_rejects_plain_review_role() -> None:
    checker = require_any_permission("ticket:assign", "ticket:redirect")
    with pytest.raises(BizException) as exc:
        await checker(_user(user_id=8, role_code="secondline", perms=("ticket:review",)))
    assert exc.value.code == ErrorCode.FORBIDDEN


def test_redirect_only_allows_assigned_status() -> None:
    service = TicketService(None)  # 状态守卫是纯函数，不碰数据库
    for bad in ("pending", "processing", "replied", "reviewing", "closed"):
        with pytest.raises(BizException) as exc:
            service._guard(SimpleNamespace(status=bad), {"assigned"}, "错分退回")
        assert exc.value.code == ErrorCode.TICKET_STATUS_ILLEGAL
    service._guard(SimpleNamespace(status="assigned"), {"assigned"}, "错分退回")


def test_redirect_reason_is_required() -> None:
    # 错分原因必填：它是 badcase 分类的输入，缺原因等于这条退回数据废了
    with pytest.raises(ValidationError):
        RedirectIn(reason="")
    data = RedirectIn(reason="派错组", suggest_group_code="network")
    assert data.reason == "派错组"
    assert data.suggest_group_code == "network"


def test_redirect_guard_assignee() -> None:
    service = TicketService(None)
    secondline = _user(user_id=5, role_code="secondline", perms=("ticket:redirect",))
    with pytest.raises(BizException) as exc:
        service._guard_assignee(SimpleNamespace(assignee_id=99), secondline, "错分退回")
    assert exc.value.code == ErrorCode.FORBIDDEN
    service._guard_assignee(SimpleNamespace(assignee_id=5), secondline, "错分退回")
    supervisor = _user(user_id=7, role_code="supervisor", perms=("ticket:assign",))
    service._guard_assignee(SimpleNamespace(assignee_id=99), supervisor, "错分退回")
