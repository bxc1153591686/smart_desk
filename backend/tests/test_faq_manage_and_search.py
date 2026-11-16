"""FAQ 双入口与统一检索的离线回归。

不碰数据库：用假对象 + monkeypatch repo，验证：
- 手工新增/编辑/下架的版本语义与来源标记
- 归入既有条目时的主题一致性闸门
- FAQ 命中与知识库命中在统一引用序列里按分数竞争
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import BizException
from app.schemas.faq import FaqEntryCreateIn
from app.schemas.kb import KbSearchHit
from app.services.faq_search import merge_faq_hits
from app.services.faq_service import FaqService, _titles_related


def _user() -> SimpleNamespace:
    return SimpleNamespace(id=7, username="admin", role_code="admin", perms=[])


def _version(**kw) -> SimpleNamespace:
    base = dict(
        id=1,
        doc_key="FAQ-test",
        version_no=1,
        candidate_id=None,
        title="VPN 客户端提示超时无法连接",
        content="先检查网络，再重新导入配置",
        effective_at=datetime.now(),
        create_at=datetime.now(),
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _stub_svc(**repo_kw) -> FaqService:
    svc = FaqService(SimpleNamespace())
    svc.repo = SimpleNamespace(**repo_kw)
    svc.db = SimpleNamespace(commit=AsyncMock(), refresh=AsyncMock(), execute=AsyncMock())
    return svc


@pytest.fixture(autouse=True)
def _no_audit(monkeypatch):
    import app.services.faq_service as mod

    monkeypatch.setattr(mod.op_log_service, "record", AsyncMock())


def test_titles_related_guard():
    assert _titles_related(
        "Windows 共享盘（Z 盘）映射丢失的恢复步骤",
        "Windows 共享盘映射丢失处理（更新）",
    )
    # 历史上串主题的那对标题必须被拦住
    assert not _titles_related(
        "Windows 共享盘（Z 盘）映射丢失的恢复步骤",
        "Outlook 附件超过 20MB 无法发送",
    )


@pytest.mark.asyncio
async def test_manual_create_marks_source_and_version_one(monkeypatch):
    svc = _stub_svc(find_by_title=AsyncMock(return_value=None), add_version=lambda v: v)
    monkeypatch.setattr(FaqService, "_entry_out", staticmethod(lambda v: SimpleNamespace(
        doc_key=v.doc_key, latest_version=v.version_no, source="manual"
    )))
    out = await svc.create_entry(
        FaqEntryCreateIn(title="新 FAQ", content="步骤"), _user(), "127.0.0.1"
    )
    assert out.source == "manual"
    assert out.latest_version == 1


@pytest.mark.asyncio
async def test_manual_update_creates_next_version(monkeypatch):
    current = _version(version_no=3)
    svc = _stub_svc(
        get_latest=AsyncMock(return_value=current),
        find_by_title=AsyncMock(return_value=None),
        add_version=lambda v: v,
    )
    captured = {}
    monkeypatch.setattr(FaqService, "_entry_out", staticmethod(lambda v: (
        captured.setdefault("v", v) or SimpleNamespace(latest_version=v.version_no)
    )))
    from app.schemas.faq import FaqEntryUpdateIn

    await svc.update_entry(
        "FAQ-test", FaqEntryUpdateIn(title="新标题", content="新内容"), _user(), None
    )
    assert captured["v"].version_no == 4
    assert captured["v"].candidate_id is None


@pytest.mark.asyncio
async def test_offline_soft_deletes_all_versions():
    svc = _stub_svc(
        get_latest=AsyncMock(return_value=_version()),
        offline=AsyncMock(return_value=2),
    )
    assert await svc.offline_entry("FAQ-test", _user(), None) == 2
    svc.repo.offline.assert_awaited_once_with("FAQ-test")


@pytest.mark.asyncio
async def test_confirm_rejects_cross_topic_merge():
    svc = _stub_svc(
        get_candidate=AsyncMock(
            return_value=_version(is_deleted=0, proposer_id=1, status="pending")
        ),
        latest_version_no=AsyncMock(return_value=2),
        get_latest=AsyncMock(
            return_value=_version(version_no=2, title="Windows 共享盘（Z 盘）映射丢失的恢复步骤")
        ),
    )
    data = SimpleNamespace(
        doc_key="FAQ-e5f40efdc589",
        title="Outlook 附件超过 20MB 无法发送",
        content="改用网盘链接",
        remark=None,
    )
    with pytest.raises(BizException) as exc:
        await svc.confirm(1, data, _user(), "127.0.0.1")
    assert "主题不一致" in exc.value.msg


def _hit(doc: str, score: float) -> KbSearchHit:
    return KbSearchHit(
        chunk_id=1,
        document_id=1,
        doc_name=doc,
        chunk_index=0,
        score=score,
        content="x",
        citation=doc,
    )


def test_merge_faq_hits_reorders_by_score():
    kb = [_hit("知识库", 0.55)]
    faq = [_hit("FAQ：共享盘", 0.82)]
    merged = merge_faq_hits(kb, faq, top_k=5)
    assert [h.doc_name for h in merged] == ["FAQ：共享盘", "知识库"]


def test_merge_faq_hits_respects_top_k():
    kb = [_hit("kb1", 0.9), _hit("kb2", 0.8)]
    faq = [_hit("faq", 0.85)]
    merged = merge_faq_hits(kb, faq, top_k=2)
    assert [h.doc_name for h in merged] == ["kb1", "faq"]
