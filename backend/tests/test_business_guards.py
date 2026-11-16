"""业务红线的离线回归：评估口径与 RAG 工具阈值闸。

这两处都不需要真数据库：
- EvalService._passed 是纯函数
- _rag_search 只依赖 KbService.search 的返回值，可 monkeypatch

背景（2026-11-16 全面审查）：此前"执行失败被算通过"和"低分片段被当依据"
都会让评估结果虚高、Agent 写出没有依据的分派建议。
"""

from types import SimpleNamespace

from app.agents import tools
from app.core.config import settings
from app.services.eval_service import EvalService


def _case(min_chunks: int = 0, min_docs: int = 1):
    return SimpleNamespace(min_chunks=min_chunks, min_docs=min_docs)


def _run(*, answer: str | None = None, insufficient: int = 0, grounded: int = 0, **extra):
    return SimpleNamespace(
        answer=answer, insufficient=insufficient, grounded=grounded, **extra
    )


def test_out_of_corpus_execution_failure_is_not_passed() -> None:
    # 模型 429/超时后 except 分支会置 grounded=0、insufficient=0；
    # 旧口径 `insufficient or not grounded` 会把它算成通过，命中率虚高。
    failed = _run(answer="[执行失败] 429 Too Many Requests")
    assert EvalService._passed(_case(0), failed) is False

    # 正常判"资料不足"仍然算通过，别把原来的口径一起改掉
    ok = _run(answer="现有资料未覆盖该问题", insufficient=1, grounded=0)
    assert EvalService._passed(_case(0), ok) is True


def test_in_corpus_case_still_uses_chunk_thresholds() -> None:
    case = _case(min_chunks=2)
    assert EvalService._passed(case, _run(hit_chunks=2, hit_docs=1)) is True
    assert EvalService._passed(case, _run(hit_chunks=1, hit_docs=1)) is False


async def test_rag_search_rejects_all_low_score_hits(monkeypatch) -> None:
    low = SimpleNamespace(doc_name="某文档.md", chunk_index=0, score=0.3, content="片段正文")

    class _FakeKb:
        def __init__(self, _db) -> None:
            pass

        async def search(self, *_args, **_kwargs):
            return SimpleNamespace(hits=[low])

    monkeypatch.setattr(tools, "KbService", _FakeKb)

    result = await tools._rag_search({"query": "年假多少天"}, None, None)

    assert "资料不足" in result.summary
    assert result.data["hits"] == []
    assert result.data["raw_hit_count"] == 1


async def test_rag_search_keeps_hits_above_threshold(monkeypatch) -> None:
    high = SimpleNamespace(
        doc_name="网络与VPN故障处理指引.md",
        chunk_index=1,
        score=settings.rag_min_score + 0.1,
        content="VPN 断线排查步骤",
    )

    class _FakeKb:
        def __init__(self, _db) -> None:
            pass

        async def search(self, *_args, **_kwargs):
            return SimpleNamespace(hits=[high])

    monkeypatch.setattr(tools, "KbService", _FakeKb)

    result = await tools._rag_search({"query": "VPN 断开"}, None, None)

    assert "资料不足" not in result.summary
    assert len(result.data["hits"]) == 1
