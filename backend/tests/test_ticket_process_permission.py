"""二线处理权限回归：分派后必须能回复，且不能改别人的单。

背景：二线角色只有 ticket:review，没有 ticket:assign；此前 reply/submit-review
只认 ticket:assign，导致"分派给二线 → 二线页面无数据 → 就算有数据也点不动"。
这里同时锁住两件事：
1. 权限层对 assign/review 放行（OR）；
2. Service 层对二线做归属校验（防止 review 权被拿去改派给别人的工单）。
"""

from types import SimpleNamespace

import pytest

from app.core.deps import CurrentUser, require_any_permission
from app.core.exceptions import BizException, ErrorCode
from app.services.ticket_service import TicketService


def _user(*, user_id: int, role_code: str, perms: tuple[str, ...]) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        username=role_code,
        name=role_code,
        role_code=role_code,
        perms=frozenset(perms),
    )


async def test_process_dependency_accepts_assign_or_review() -> None:
    checker = require_any_permission("ticket:assign", "ticket:review")

    secondline = await checker(
        _user(user_id=5, role_code="secondline", perms=("ticket:review",))
    )
    frontline = await checker(
        _user(user_id=6, role_code="frontline", perms=("ticket:assign",))
    )
    admin = await checker(_user(user_id=1, role_code="admin", perms=()))

    assert {u.id for u in (secondline, frontline, admin)} == {5, 6, 1}


async def test_process_dependency_rejects_viewer() -> None:
    checker = require_any_permission("ticket:assign", "ticket:review")
    with pytest.raises(BizException) as exc:
        await checker(_user(user_id=9, role_code="viewer", perms=("ticket:view",)))
    assert exc.value.code == ErrorCode.FORBIDDEN


def test_secondline_guard_rejects_other_assignee_but_allows_self() -> None:
    service = TicketService(None)  # 归属校验是纯函数，不碰数据库
    secondline = _user(user_id=5, role_code="secondline", perms=("ticket:review",))

    with pytest.raises(BizException) as exc:
        service._guard_assignee(SimpleNamespace(assignee_id=99), secondline, "回复")
    assert exc.value.code == ErrorCode.FORBIDDEN
    assert "其他工程师" in exc.value.msg

    # 指派给自己：放行
    service._guard_assignee(SimpleNamespace(assignee_id=5), secondline, "回复")

    # 主管/管理员有全局处理能力，不受归属限制
    supervisor = _user(user_id=7, role_code="supervisor", perms=("ticket:assign",))
    service._guard_assignee(SimpleNamespace(assignee_id=99), supervisor, "回复")
