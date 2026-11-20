"""FAQ 候选链路的断链回归。

- Agent 草稿落库必须保住 source_event_ids，否则候选页显示"0 条"、溯源断裂
- 复核权在主管（faq:confirm），起草人自审被 Service 层拦住
- ticket_query 工具契约的状态枚举不含废弃值，且与真实状态机一致
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.agents.registry import AGENT_MAP
from app.agents.tools import TOOLS
from app.core.exceptions import BizException
from app.schemas.faq import FaqCandidateCreateIn
from app.services.faq_service import FaqService


@pytest.fixture(autouse=True)
def _no_audit(monkeypatch):
    import app.services.faq_service as mod

    monkeypatch.setattr(mod.op_log_service, "record", AsyncMock())


def _user(uid=7, role="supervisor"):
    return SimpleNamespace(id=uid, username="u", role_code=role, perms=[])


async def test_propose_keeps_source_event_ids(monkeypatch):
    """Agent 草稿经 faqApi.propose 落库时，来源事件 id 必须原样带进候选。"""
    captured = {}

    def fake_add(candidate):
        captured["candidate"] = candidate

    svc = FaqService(SimpleNamespace())
    svc.repo = SimpleNamespace(add=fake_add)
    svc.db = SimpleNamespace(commit=AsyncMock(), refresh=AsyncMock(), execute=AsyncMock())
    monkeypatch.setattr(
        FaqService,
        "_candidate_out",
        AsyncMock(side_effect=lambda c: SimpleNamespace(source_event_ids=c.source_event_ids)),
    )

    out = await svc.propose(
        FaqCandidateCreateIn(
            title="共享盘文件被锁定无法编辑",
            content="现象…处理…验证…",
            source_event_ids=[33, 34],
        ),
        _user(uid=3, role="frontline"),
        None,
    )
    assert out.source_event_ids == [33, 34]
    assert captured["candidate"].source_event_ids == [33, 34]
    assert captured["candidate"].proposer_id == 3
    assert captured["candidate"].status == "pending"


async def test_confirm_rejects_self_review(monkeypatch):
    """起草人不能复核自己的候选——方案 A 下主管是复核人，红线仍要在 Service 层生效。"""
    candidate = SimpleNamespace(
        id=1,
        title="t",
        content="c",
        status="pending",
        proposer_id=7,
        source_event_ids=None,
    )
    svc = FaqService(SimpleNamespace())
    svc.repo = SimpleNamespace()
    monkeypatch.setattr(FaqService, "_require_candidate", AsyncMock(return_value=candidate))

    with pytest.raises(BizException) as e:
        await svc.confirm(
            1, SimpleNamespace(doc_key=None, title="t", content="c", remark=""), _user(uid=7), None
        )
    assert e.value.code == 3003 or "起草人不能复核" in str(e.value.msg)


def test_faq_agent_positioned_for_closed_effective_tickets():
    """Agent 文案必须对齐真实流程：验收闭环后整理、主管复核，不再写'二线复核'。"""
    spec = AGENT_MAP["faq_draft"]
    blob = " ".join(
        [spec.goal, spec.scenario, *spec.confirm_points, *spec.flow, spec.default_prompt]
    )
    assert "主管复核" in blob or "主管复核" in spec.default_prompt
    assert "二线复核" not in blob
    assert "closed" in spec.default_prompt
    assert "报单员验收" in spec.default_prompt


def test_ticket_query_status_enum_matches_state_machine():
    """工具契约状态枚举不得含废弃值 replied/reviewing，且必须含 pending_confirm。"""
    params = {p.name: p for p in TOOLS["ticket_query"].params}
    desc = params["status"].desc
    assert "pending_confirm" in desc
    assert "replied" not in desc
    assert "reviewing" not in desc
