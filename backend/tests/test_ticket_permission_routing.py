"""权限类工单的路由约束。

三类真问题锁在这里：
1. 权限类单被改派到桌面组 → 二线既不能退回一线（红线）、又不该处理账号问题，
   这张单彻底卡死。所以分派时把分组锁在「账号权限」组。
2. 建单时误选账号组打上 is_permission=1，之后改派到别的组仍带着标记，
   二线看着"门禁卡损坏"却点不出「错分退回」→ 权限类口径要随分组/标题重算。
3. 权限类退不回一线是对的，但"派错了组"仍要能纠正 → 改成转派账号组二线：
   状态保持 assigned、不打 is_redirected（它压根没回一线）。
"""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.ticket import BizTicket
from app.schemas.ticket import AdoptIn, RedirectIn
from app.services import ticket_rules, ticket_service
from app.services.ticket_service import TicketService


def _user(
    *, user_id: int, role_code: str, expert_group: str | None = None, name: str = "测试"
) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        username=f"u{user_id}",
        name=name,
        role_code=role_code,
        perms=frozenset(),
        expert_group=expert_group,
    )


def _staff(
    *, user_id: int, name: str, expert_group: str | None, status: int = 1
) -> SimpleNamespace:
    """sys_user 的最小替身：只带分派/转派校验用到的字段。"""
    return SimpleNamespace(
        id=user_id,
        name=name,
        username=f"u{user_id}",
        expert_group=expert_group,
        status=status,
        role_id=2,
    )


class _Repo:
    def __init__(self, ticket: BizTicket) -> None:
        self.ticket = ticket
        self.events: list = []

    async def get_by_id(self, _ticket_id: int) -> BizTicket:
        return self.ticket

    def add_event(self, event) -> None:
        self.events.append(event)


class _Db:
    async def commit(self) -> None:
        return None

    async def flush(self) -> None:
        return None


class _Users:
    def __init__(self, *rows: SimpleNamespace) -> None:
        self.rows = {r.id: r for r in rows}

    async def get_by_id(self, user_id: int):
        return self.rows.get(user_id)

    async def names_by_ids(self, ids: list[int]) -> dict[int, str]:
        return {i: self.rows[i].name for i in ids if i in self.rows}


class _Roles:
    async def get_by_id(self, _role_id: int):
        return SimpleNamespace(code="secondline")


class _Dicts:
    async def list_by_type(self, _type: str):
        return [
            SimpleNamespace(dict_key=code, dict_value=code)
            for code in ("desk", "network", "app", "account", "hardware")
        ]


def _service(monkeypatch, ticket: BizTicket, *staff: SimpleNamespace) -> TicketService:
    service = TicketService(None)
    service.repo = _Repo(ticket)
    service.db = _Db()
    service.users = _Users(*staff)
    service.roles = _Roles()
    service.dicts = _Dicts()

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ticket_service.op_log_service, "record", _noop)
    return service


def _ticket(**overrides) -> BizTicket:
    fields = {
        "id": 1,
        "ticket_no": "TS-20261119-0002",
        "title": "门禁卡刷卡无反应无法进入园区",
        "description": "东门闸机刷卡无反应，换其他卡正常，怀疑芯片损坏需补办。",
        "group_code": "desk",
        "status": "assigned",
        "is_permission": 0,
        "is_redirected": 0,
        "is_returned": 0,
        "batch_id": None,
        "assignee_id": 5,
        "reporter_id": 2,
        "reporter_campus": "总部",
        "create_at": datetime(2026, 11, 19, 20, 34),
        "closed_at": None,
    }
    fields.update(overrides)
    return BizTicket(**fields)


# ---------------------------------------------------------------- 口径重算


def test_permission_flag_follows_group_and_text() -> None:
    # 账号组一律权限类，不论标题写什么
    assert ticket_rules.resolve_permission("account", "打印机卡纸", "") == 1
    # 别的组只要标题/描述命中账号语义词，仍是权限类（不能靠改组绕过红线）
    assert ticket_rules.resolve_permission("desk", "申请开通账号", "") == 1
    # 组和文本都不像权限问题 → 普通单：这是"改出账号组后能退回"的前提
    assert ticket_rules.resolve_permission("desk", "门禁卡刷卡无反应", "") == 0


# ---------------------------------------------------------------- 分派侧


async def test_adopt_rejects_permission_ticket_moved_to_other_group(monkeypatch) -> None:
    ticket = _ticket(
        group_code="account",
        status="pending",
        is_permission=1,
        assignee_id=None,
        title="申请为来访审计人员开通临时门禁",
        description="外部审计人员来访一周，需开通访客临时门禁通行权限。",
    )
    service = _service(
        monkeypatch,
        ticket,
        _staff(user_id=2, name="张敏", expert_group=None),
        _staff(user_id=9, name="周国", expert_group="desk"),
    )
    supervisor = _user(user_id=1, role_code="supervisor")

    with pytest.raises(BizException) as exc:
        await service.adopt(1, AdoptIn(assignee_id=9, group_code="desk"), supervisor, None)
    assert exc.value.code == ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE
    assert "账号权限" in exc.value.msg
    # 拒绝必须是"整笔不生效"：组和处理人都不能被改掉一半
    assert ticket.group_code == "account"
    assert ticket.assignee_id is None


async def test_adopt_requires_secondline_when_moving_into_account_group(monkeypatch) -> None:
    # 普通单改到账号组也要按权限类走：原来只看历史标记，等于给红线留了侧门
    ticket = _ticket(group_code="desk", status="pending", is_permission=0, assignee_id=None)
    service = _service(
        monkeypatch,
        ticket,
        _staff(user_id=2, name="张敏", expert_group=None),
        _staff(user_id=6, name="李娜", expert_group=None),
    )

    # 角色查询固定返回 secondline，这里换个返回 frontline 的桩来模拟"派给一线"
    class _FrontlineRoles:
        async def get_by_id(self, _role_id: int):
            return SimpleNamespace(code="frontline")

    service.roles = _FrontlineRoles()
    supervisor = _user(user_id=1, role_code="supervisor")

    with pytest.raises(BizException) as exc:
        await service.adopt(1, AdoptIn(assignee_id=6, group_code="account"), supervisor, None)
    assert exc.value.code == ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE


# ---------------------------------------------------------------- 二线侧


async def test_permission_redirect_without_transferee_is_rejected(monkeypatch) -> None:
    ticket = _ticket(is_permission=1, group_code="account", assignee_id=5)
    service = _service(
        monkeypatch,
        ticket,
        _staff(user_id=5, name="周国", expert_group="account"),
        _staff(user_id=2, name="张敏", expert_group=None),
    )
    handler = _user(user_id=5, role_code="secondline", expert_group="account")

    with pytest.raises(BizException) as exc:
        await service.redirect(1, RedirectIn(reason="派错组了"), handler, None)
    assert exc.value.code == ErrorCode.PARAM_INVALID
    assert "不能退回一线" in exc.value.msg
    # 退回路径没有被误走：状态仍是 assigned，没回 pending 池
    assert ticket.status == "assigned"
    assert ticket.is_redirected == 0


async def test_permission_redirect_rejects_non_account_transferee(monkeypatch) -> None:
    ticket = _ticket(is_permission=1, group_code="account", assignee_id=5)
    service = _service(
        monkeypatch,
        ticket,
        _staff(user_id=5, name="周国", expert_group="account"),
        _staff(user_id=8, name="李娜", expert_group="desk"),
    )
    handler = _user(user_id=5, role_code="secondline", expert_group="account")

    with pytest.raises(BizException) as exc:
        await service.redirect(1, RedirectIn(reason="派错组了", transferee_id=8), handler, None)
    assert exc.value.code == ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE
    assert ticket.assignee_id == 5


async def test_permission_redirect_transfers_instead_of_returning_to_frontline(monkeypatch) -> None:
    # 存量脏单：权限类却落在桌面组。转派顺手把它归位到账号组，而不是退回一线
    ticket = _ticket(
        is_permission=1,
        group_code="desk",
        assignee_id=5,
        title="申请为来访审计人员开通临时门禁",
    )
    service = _service(
        monkeypatch,
        ticket,
        _staff(user_id=5, name="周国", expert_group="desk"),
        _staff(user_id=2, name="张敏", expert_group=None),
        _staff(user_id=9, name="王芳", expert_group="account"),
    )
    handler = _user(user_id=5, role_code="secondline", expert_group="desk")
    data = RedirectIn(reason="账号开通问题，应归账号权限组", transferee_id=9)

    out = await service.redirect(1, data, handler, None)

    assert out.status == "assigned"  # 没回一线待分派池
    assert out.group_code == "account"  # 顺手归位
    assert out.assignee_id == 9  # 换成账号组二线
    assert out.is_permission == 1
    assert out.is_redirected == 0  # 一线队列不该出现这张单的红标

    event = service.repo.events[-1]
    assert event.action == "redirect"
    assert event.payload["mode"] == "transfer"
    assert event.payload["from_group"] == "desk"
    assert event.payload["to_group"] == "account"
    assert event.payload["to_assignee_id"] == 9
