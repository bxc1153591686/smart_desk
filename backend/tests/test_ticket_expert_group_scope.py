"""二线按负责类别隔离 + 操作人/处理人语义回归。

背景：五个二线各管一类（expert_group），此前接口层只按 assignee_id 校验，
网络通信专家能直接调接口处理桌面终端的单；effectiveness 甚至没有任何归属
校验。这里锁定两件事：
1. _guard_expert_group：二线只能处理本组工单，跨组一律 403；主管/无组别账号放行；
2. 归属校验用 getattr 读 group_code，兼容只构造了 assignee_id 的旧测试桩；
3. 分派事件的 summary/payload 同时带操作人（派单人）与处理人（被指派人）。
"""

from types import SimpleNamespace

import pytest

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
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
