"""工单闭环 → FAQ 候选自动进池的回归。

- 有效关单同步落一条 pending 候选，proposer_id=None（系统/Agent 起草，自审红线不触发）
- 幂等：同一标题只生成一条
- 后台精修只回写仍是 pending 的系统候选，不动主管已复核的、不动人工填报的
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.faq_service import FaqService


@pytest.fixture(autouse=True)
def _no_audit(monkeypatch):
    import app.services.faq_service as mod

    monkeypatch.setattr(mod.op_log_service, "record", AsyncMock())


def _svc_with_repo(rows):
    svc = FaqService(SimpleNamespace())
    svc.repo = SimpleNamespace(
        list_candidates=AsyncMock(return_value=(rows, len(rows))),
        add=lambda c: None,
    )
    svc.db = SimpleNamespace(commit=AsyncMock(), refresh=AsyncMock())
    return svc


async def test_auto_creates_system_candidate():
    """首次闭环落 pending 候选，起草人为 None。"""
    svc = _svc_with_repo([])
    captured = {}

    def add(c):
        captured["c"] = c
        c.id = 42  # 模拟 refresh 后拿到自增 id

    svc.repo.add = add
    cid = await svc.auto_from_closed_ticket(
        "TS-X-0001", "打印机卡纸无法打印", "【现象】…", [394, 395]
    )
    assert cid == 42
    c = captured["c"]
    assert c.title == "打印机卡纸无法打印"
    assert c.status == "pending"
    assert c.proposer_id is None
    assert c.source_event_ids == [394, 395]


async def test_auto_is_idempotent_by_exact_title():
    """同标题候选已存在（哪怕模糊命中）则跳过，不重复生成。"""
    existing = SimpleNamespace(title="打印机卡纸无法打印")
    svc = _svc_with_repo([existing])
    cid = await svc.auto_from_closed_ticket("TS-X-0001", "打印机卡纸无法打印", "…", [1])
    assert cid is None
    svc.db.commit.assert_not_awaited()


async def test_refine_only_pending_system_candidate():
    """后台精修只改仍 pending 且 proposer_id=None 的候选。"""
    svc = FaqService(SimpleNamespace())
    svc.db = SimpleNamespace(commit=AsyncMock())

    system_pending = SimpleNamespace(
        title="旧", content="旧", status="pending", proposer_id=None, is_deleted=0
    )
    svc.repo = SimpleNamespace(get_candidate=AsyncMock(return_value=system_pending))
    assert await svc.refine_auto_draft(1, "新标题", "新内容") is True
    assert system_pending.title == "新标题"
    assert system_pending.content == "新内容"

    # 主管已复核的候选不回写
    approved = SimpleNamespace(
        title="定稿", content="定稿", status="approved", proposer_id=None, is_deleted=0
    )
    svc.repo.get_candidate.return_value = approved
    assert await svc.refine_auto_draft(2, "覆盖", "覆盖") is False
    assert approved.title == "定稿"

    # 人工填报的候选不回写
    human = SimpleNamespace(
        title="人工", content="人工", status="pending", proposer_id=7, is_deleted=0
    )
    svc.repo.get_candidate.return_value = human
    assert await svc.refine_auto_draft(3, "覆盖", "覆盖") is False
    assert human.title == "人工"
