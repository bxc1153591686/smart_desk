"""向量化的两条硬约束：stub 只能在测试环境启用、向量必须确定性且归一化。

不测 DashScope 真实调用：单测不该依赖网络与密钥，那条链路由联调 curl 覆盖。
"""

import pytest

from app.core.config import settings
from app.core.exceptions import BizException, ErrorCode
from app.rag.embedder import StubEmbedder


def test_stub_refused_outside_test_env() -> None:
    """stub 语义能力为零，跑到演示或生产里会静默毁掉检索质量，必须在构造处就拦住。"""
    assert settings.app_env != "test"
    with pytest.raises(BizException) as exc:
        StubEmbedder()
    assert exc.value.code == ErrorCode.KB_EMBEDDING_FAILED


@pytest.mark.asyncio
async def test_stub_is_deterministic_and_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "app_env", "test")
    emb = StubEmbedder(dim=256)

    a1, a2 = await emb.embed(["打印机卡纸怎么处理", "打印机卡纸怎么处理"])
    assert a1 == a2, "同一文本两次向量化结果必须一致，否则没法复现检索结果"
    assert len(a1) == 256
    norm = sum(v * v for v in a1) ** 0.5
    assert abs(norm - 1.0) < 1e-6, "未归一化的向量会让余弦相似度失去可比性"


@pytest.mark.asyncio
async def test_stub_prefers_shared_ngrams(monkeypatch: pytest.MonkeyPatch) -> None:
    """哈希向量没有语义，但共享字符二元组的文本应当更相近——这正好验证余弦通路。"""
    monkeypatch.setattr(settings, "app_env", "test")
    emb = StubEmbedder(dim=512)
    base, near, far = await emb.embed(["打印机卡纸怎么处理", "打印机卡纸了", "离职流程怎么走"])
    dot = lambda x, y: sum(i * j for i, j in zip(x, y, strict=True))  # noqa: E731
    assert dot(base, near) > dot(base, far)


@pytest.mark.asyncio
async def test_stub_handles_empty_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "app_env", "test")
    assert await StubEmbedder(dim=64).embed([]) == []
