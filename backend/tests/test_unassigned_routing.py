"""方案 A：报单不分组 → 一线定组的流程回归。

锁住四件事：
1. 单条报修与批量导入建单都写 unassigned，不再用关键词规则预判组；
2. 建单时权限类只按标题/描述文本判（没有组可依赖），且不再因"判不出组"失败；
3. adopt() 是唯一写真实组的入口：未选组拒绝、权限类必须落账号组、定组后标记重算；
4. 哨兵不进字典/关键词表，显示名有兜底。
"""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.ticket import BizTicket
from app.schemas.ticket import AdoptIn, TicketCreateIn
from app.services import ticket_rules
from app.services.ticket_service import TicketService


def _user(role_code="reporter", user_id=2) -> CurrentUser:
    return CurrentUser(
        id=user_id,
        username=f"u{user_id}",
        name="张敏",
        role_code=role_code,
        perms=frozenset(),
        expert_group=None,
    )


class _CreateRepo:
    """create() 用到的最小 repo 替身。"""

    def __init__(self) -> None:
        self.tickets: list[BizTicket] = []
        self.events: list = []

    async def next_no(self, _prefix: str) -> str:
        return "TS-20261120-0099"

    def add(self, ticket: BizTicket) -> BizTicket:
        self.tickets.append(ticket)
        return ticket

    def add_event(self, event) -> None:
        self.events.append(event)


class _CreateDb:
    """flush 后给 ORM 对象补上数据库会填的默认值，让出参转换能过。"""

    def __init__(self) -> None:
        self.seq = 0

    async def flush(self) -> None:
        self.seq += 1

    async def commit(self) -> None:
        return None

    async def refresh(self, ticket) -> None:
        ticket.id = self.seq
        ticket.is_redirected = 0
        ticket.is_returned = 0
        ticket.create_at = datetime.now()


class _Dicts:
    async def list_by_type(self, _type: str):
        return [
            SimpleNamespace(dict_key=code, dict_value=code)
            for code in ("desk", "network", "app", "account", "hardware")
        ]


class _Users:
    async def get_by_id(self, _id):
        return None

    async def names_by_ids(self, _ids):
        return {}


async def _create(monkeypatch, title: str, description: str = "") -> BizTicket:
    service = TicketService(_CreateDb())
    service.repo = _CreateRepo()
    service.dicts = _Dicts()
    service.users = _Users()

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr("app.services.ticket_service.op_log_service.record", _noop)
    await service.create(
        TicketCreateIn(title=title, description=description or None), _user(), None
    )
    # 返回出参不带 ORM 的可变字段语义，直接从 repo 取落库对象
    return service.repo.tickets[-1]


# ---------------------------------------------------------------- 建单


async def test_create_writes_unassigned_without_keyword_guess(monkeypatch) -> None:
    # 标题里有"打印机"关键词，旧逻辑会直接判 desk；现在必须留空给一线定组
    ticket = await _create(monkeypatch, "打印机卡纸", "4 楼打印机")
    assert ticket.group_code == ticket_rules.UNASSIGNED
    assert ticket.status == "pending"


async def test_create_accepts_unmatched_title_and_marks_permission_by_text(monkeypatch) -> None:
    # 规则判不出组的标题也能提单（旧逻辑直接报错"无法判定专业组"）
    ticket = await _create(monkeypatch, "会议麦克风有杂音")
    assert ticket.group_code == ticket_rules.UNASSIGNED

    # 权限类只按文本判：含"账号"即标记，不依赖任何组
    perm = await _create(monkeypatch, "会议号进不去", "用自己的账号登录进不去")
    assert perm.group_code == ticket_rules.UNASSIGNED
    assert perm.is_permission == 1


def test_group_label_covers_unassigned() -> None:
    assert ticket_rules.GROUP_LABEL[ticket_rules.UNASSIGNED] == "待定组"
    # 哨兵不能混进关键词表，否则规则会把单建议成 unassigned
    assert ticket_rules.UNASSIGNED not in ticket_rules.GROUP_KEYWORDS


# ---------------------------------------------------------------- 定组


def _adopt_ticket(**overrides) -> BizTicket:
    fields = {
        "id": 1,
        "ticket_no": "TS-20261120-0099",
        "title": "会议麦克风有杂音",
        "description": "",
        "reporter_id": 2,
        "group_code": ticket_rules.UNASSIGNED,
        "status": "pending",
        "is_permission": 0,
        "is_redirected": 0,
        "is_returned": 0,
        "batch_id": None,
        "assignee_id": None,
        "reporter_campus": None,
        "create_at": datetime.now(),
        "closed_at": None,
    }
    fields.update(overrides)
    return BizTicket(**fields)


class _AdoptRepo:
    def __init__(self, ticket: BizTicket) -> None:
        self.ticket = ticket
        self.events: list = []

    async def get_by_id(self, _id):
        return self.ticket

    def add_event(self, event) -> None:
        self.events.append(event)


class _AdoptUsers:
    def __init__(self, assignee) -> None:
        self.assignee = assignee

    async def get_by_id(self, _id):
        return self.assignee

    async def names_by_ids(self, ids):
        return {}


class _AdoptRoles:
    async def get_by_id(self, _id):
        return SimpleNamespace(code="secondline")


def _adopt_service(monkeypatch, ticket: BizTicket, assignee) -> TicketService:
    service = TicketService(_CreateDb())
    service.repo = _AdoptRepo(ticket)
    service.users = _AdoptUsers(assignee)
    service.roles = _AdoptRoles()
    service.dicts = _Dicts()

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr("app.services.ticket_service.op_log_service.record", _noop)
    return service


def _assignee(group="desk", user_id=9) -> SimpleNamespace:
    return SimpleNamespace(
        id=user_id,
        name="周国",
        username="u9",
        expert_group=group,
        status=1,
        role_id=2,
    )


async def test_adopt_rejects_when_group_not_selected(monkeypatch) -> None:
    """未定组单不能带着 unassigned 直接分派，必须显式选组。"""
    ticket = _adopt_ticket()
    service = _adopt_service(monkeypatch, ticket, _assignee())
    supervisor = _user("supervisor", 1)

    with pytest.raises(BizException) as exc:
        await service.adopt(1, AdoptIn(assignee_id=9), supervisor, None)
    assert exc.value.code == ErrorCode.PARAM_INVALID
    assert "选定专业组" in exc.value.msg
    # 校验失败必须整笔不生效
    assert ticket.group_code == ticket_rules.UNASSIGNED
    assert ticket.status == "pending"


async def test_adopt_writes_group_and_recomputes_permission(monkeypatch) -> None:
    """一线采纳时把确认的组写入，并根据组+文本重算权限标记。"""
    ticket = _adopt_ticket(title="申请开通账号", is_permission=1)
    service = _adopt_service(monkeypatch, ticket, _assignee(group="account"))
    supervisor = _user("supervisor", 1)

    await service.adopt(1, AdoptIn(assignee_id=9, group_code="account"), supervisor, None)
    assert ticket.group_code == "account"
    assert ticket.is_permission == 1
    assert ticket.status == "assigned"
    assert ticket.assignee_id == 9


async def test_adopt_rejects_permission_ticket_in_other_group(monkeypatch) -> None:
    """权限类单即使一线选了别的组，也必须被拦回账号组（红线不因定组时点后移而失效）。"""
    ticket = _adopt_ticket(title="申请开通账号", is_permission=1)
    service = _adopt_service(monkeypatch, ticket, _assignee(group="desk"))
    supervisor = _user("supervisor", 1)

    with pytest.raises(BizException) as exc:
        await service.adopt(1, AdoptIn(assignee_id=9, group_code="desk"), supervisor, None)
    assert exc.value.code == ErrorCode.TICKET_PERMISSION_FORCE_SECOND_LINE
    assert ticket.group_code == ticket_rules.UNASSIGNED


# ---------------------------------------------------------------- 归并


class _ScanRepo:
    def __init__(self, tickets: list[BizTicket]) -> None:
        self.pending = tickets
        self.batches: list = []

    async def pending_without_batch(self) -> list[BizTicket]:
        return self.pending

    async def find_batch_by_sig(self, _sig: str):
        return None

    def add_batch(self, batch) -> None:
        self.batches.append(batch)

    async def flush(self) -> None:
        return None


async def test_scan_batches_skips_unassigned_tickets(monkeypatch) -> None:
    """未定组单不进归并：否则两张不同专业的单会因同一个 unassigned 指纹被凑成一批。"""
    a = _adopt_ticket(
        id=1, ticket_no="TS-1", group_code=ticket_rules.UNASSIGNED, title="摄像头黑屏"
    )
    b = _adopt_ticket(
        id=2, ticket_no="TS-2", group_code=ticket_rules.UNASSIGNED, title="摄像头黑屏"
    )
    service = TicketService(_CreateDb())
    service.repo = _ScanRepo([a, b])
    service.dicts = _Dicts()

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr("app.services.ticket_service.op_log_service.record", _noop)
    result = await service.scan_batches(_user("supervisor", 1), None)
    assert result == []
    assert a.batch_id is None and b.batch_id is None
