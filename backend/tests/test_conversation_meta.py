"""会话状态类提问的回归：这类问题只能读历史，不能走检索。

钉住三件事：
1. 识别不能误伤业务追问（"上一个问题里提到的地址在哪查"是查资料，不是回顾对话）；
2. "上一个问题"必须取**最后一条**用户提问——线上曾经答成更早的那一轮；
3. 命中后 Service 不检索、不调模型，检索方式记为 conversation。
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.models.chat import AiChatSession
from app.rag import conversation, pipeline
from app.schemas.chat import ChatAskIn
from app.services.chat_service import ChatService
from app.services.kb_service import KbService

HISTORY = [
    {"role": "user", "content": "公司一线一共有几个账号"},
    {"role": "assistant", "content": "现有资料未覆盖这个问题，建议补充文档后重试。"},
    {"role": "user", "content": "公司内网连不上怎么办"},
    {"role": "assistant", "content": "先区分是 VPN 没连上，还是连上后访问不了内网系统。"},
]


def _user() -> SimpleNamespace:
    return SimpleNamespace(id=7, username="frontline", role_code="frontline", perms=[])


# ---------------------------------------------------------------- 识别
def test_detect_last_question_phrasings():
    for text in (
        "上一个问题是什么",
        "上一个问题是什么来着？",
        "上个问题",
        "我刚才问了什么",
        "我上一条问的是什么",
        "前一个问题是什么",
        "刚才问的啥",
    ):
        assert conversation.detect(text) == "last_question", text


def test_detect_list_and_answer_phrasings():
    for text in ("我问过哪些问题", "我都问了什么", "一共问了几个问题", "问过哪些问题呢"):
        assert conversation.detect(text) == "question_list", text
    for text in ("你上一个回答是什么", "你刚才的答案是什么"):
        assert conversation.detect(text) == "last_answer", text


def test_detect_ignores_business_followups():
    # 这些看着都带"上一个/刚才"，但问的是资料，必须继续走 RAG
    for text in (
        "VPN 客户端一直停在正在连接，怎么排查？",
        "上一个问题里提到的 VPN 地址在哪查",
        "上一张工单还没处理",
        "我刚才问的问题你答错了",
        "公司内网连不上怎么办",
    ):
        assert conversation.detect(text) is None, text


# ---------------------------------------------------------------- 取事实
def test_last_question_takes_the_newest_turn():
    """回归：线上答成了更早的"账号数量"，正确答案是紧邻的上一轮。"""
    answer = conversation.compose("last_question", HISTORY)
    assert answer.answer == "你上一个问题是：「公司内网连不上怎么办」。"
    assert answer.citations == []
    assert answer.insufficient is False
    assert answer.note and "没有检索" in answer.note


def test_last_question_without_history():
    answer = conversation.compose("last_question", [])
    assert "第一个问题" in answer.answer


def test_question_list_keeps_chronological_order():
    answer = conversation.compose("question_list", HISTORY)
    assert "一共问了 2 个问题" in answer.answer
    assert answer.answer.index("公司一线") < answer.answer.index("公司内网")


def test_last_answer_quotes_previous_reply():
    answer = conversation.compose("last_answer", HISTORY)
    assert "先区分是 VPN 没连上" in answer.answer


def test_last_answer_without_history():
    assert "第一轮" in conversation.compose("last_answer", []).answer


# ---------------------------------------------------------------- 服务接线
async def test_ask_short_circuits_without_retrieval_or_model():
    svc = ChatService(SimpleNamespace())
    session = AiChatSession(
        id=1,
        user_id=7,
        title="公司内网连不上怎么办",
        agent_id="rag_qa",
        model="qwen-plus",
        message_count=4,
        create_at=datetime.now(),
    )
    ids = iter(range(100, 200))
    svc.repo = SimpleNamespace(
        get_session=AsyncMock(return_value=session),
        add_message=lambda m: setattr(m, "id", next(ids)),
        add_exec=lambda e: setattr(e, "id", next(ids)),
    )
    svc.db = SimpleNamespace(flush=AsyncMock(), commit=AsyncMock(), refresh=AsyncMock())
    svc._build_history = AsyncMock(return_value=HISTORY)

    with (
        patch.object(KbService, "search", AsyncMock()) as search,
        patch.object(pipeline, "answer", AsyncMock()) as generate,
    ):
        out = await svc.ask(ChatAskIn(question="上一个问题是什么", session_id=1), _user(), None)

    assert not search.called, "会话回顾不该检索知识库"
    assert not generate.called, "会话回顾不该调模型"
    assert out.answer.content == "你上一个问题是：「公司内网连不上怎么办」。"
    assert out.retrieval_mode == "conversation"
    assert out.rewritten_query is None
    assert out.hits == []
    assert out.modules == []
    # 没调模型就不能挂默认模型名冒充一次生成
    assert out.model == "qwen-plus"
