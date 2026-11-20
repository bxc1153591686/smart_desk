"""流式问答与提示词模板的测试。

流式最容易出的两种错：
1. 增量拼起来和最终落库正文不一致（前端显示的和数据库里存的对不上）；
2. 资料不足时仍调了模型（LLM 有机会编造）。
这里把这两条钉死，并验证两套模板的 system 段确实不同。
"""

import asyncio
from unittest.mock import patch

from app.rag import pipeline
from app.rag.llm import LlmReply
from app.rag.pipeline import RagAnswer
from app.schemas.kb import KbSearchHit


class FakeStreamLlm:
    """不碰环境/外网：只验证"增量拼接 == 终值"这个流式契约。"""

    answer = "先检查日志 [1]，再重连。"

    async def chat_stream(self, messages, *, model=None):
        for piece in (self.answer[:5], self.answer[5:]):
            yield piece
        yield LlmReply(
            content=self.answer,
            model="fake",
            provider="fake",
            token_in=1,
            token_out=2,
            cost_ms=1,
        )


def _hit(score: float = 0.8) -> KbSearchHit:
    return KbSearchHit(
        chunk_id=11,
        document_id=1,
        doc_name="网络与VPN故障处理指引.md",
        chunk_index=3,
        page_no=None,
        score=score,
        content="先检查 VPN 客户端日志",
        citation="网络与VPN故障处理指引.md #3",
    )


def test_chat_stream_yields_deltas_then_single_reply():
    async def collect():
        messages = [{"role": "user", "content": "测试问题"}]
        return [item async for item in FakeStreamLlm().chat_stream(messages)]

    items = asyncio.run(collect())
    assert len(items) > 1
    assert all(isinstance(item, str) for item in items[:-1])
    assert isinstance(items[-1], LlmReply)
    assert "".join(items[:-1]) == items[-1].content


def test_answer_stream_insufficient_never_calls_model():
    async def collect():
        return [item async for item in pipeline.answer_stream("资料外问题", [], min_score=0.52)]

    items = asyncio.run(collect())
    assert len(items) == 2  # 固定话术 + RagAnswer，没有第三个（模型回复）
    assert isinstance(items[0], str) and "现有资料未覆盖" in items[0]
    assert isinstance(items[1], RagAnswer) and items[1].insufficient is True
    assert items[1].citations == []


def test_answer_stream_delta_equals_final_answer():
    async def collect():
        return [item async for item in pipeline.answer_stream("测试问题", [_hit()])]

    with patch.object(pipeline, "get_llm", return_value=FakeStreamLlm()):
        items = asyncio.run(collect())
    final = items[-1]
    assert isinstance(final, RagAnswer)
    assert final.answer
    assert "".join(items[:-1]) == final.answer  # 页面逐字显示的和落库正文一致
    assert len(final.citations) == 1  # 引用仍由 pipeline 解析，不靠模型自己标


def test_prompt_templates_change_system_only():
    standard = pipeline.compose_messages("问", [_hit()], template="standard")
    concise = pipeline.compose_messages("问", [_hit()], template="concise")
    assert standard[0]["content"] != concise[0]["content"]
    assert "最多 3 条" in concise[0]["content"]
    assert "400 字以内" in standard[0]["content"]
    # 模板只换 system 段：资料上下文与问题必须一样，否则对比的是检索不是表达
    assert standard[1]["content"] == concise[1]["content"]
    assert standard[-1] == concise[-1]
