"""会话状态类提问：答案在对话历史里，不在知识库里。

## 为什么必须单独走一条路

RAG 的 system 提示写死了"只依据给定的【参考资料】回答"，而"我上一个问题是什么"
在资料里根本不存在。实测结果就是这样答错的：用户先问"公司一线一共有几个账号"，
再问"公司内网连不上怎么办"，然后问"上一个问题是什么"——回答成了**更早的**那个账号
问题。这不是检索坏了，也不是模型笨，是链路走错了：一边要求"只许用资料"，一边又把
历史塞给它，模型只能在两个指令之间自己找平衡。

这类问题的答案是**可以精确算出来的**：就是历史里最后一条用户消息。算出来比生成出来
更可靠（不会随温度漂移），也不花一次模型调用。所以本模块只做三件事：

1. **识别**——只看问句形态（"上一个问题/刚才问了什么/我问过哪些问题"），不做语义猜测；
   长句里出现这些词多半是业务追问（"上一个问题里提到的 VPN 地址在哪查"），不拦。
2. **取事实**——最后一条提问 / 全部提问 / 最后一条回答，直接从历史里取。
3. **组装回答**——一句人话 + 一句口径说明（为什么这条没有引用出处）。

## 与 RAG 的关系

识别命中时不检索、不调模型、不产出引用，`retrieval_mode` 记为 `conversation`，
页面上会显示成"对话上下文"而不是"向量+关键词+重排"——让演示时一眼看出"这轮没查资料"。
"""

from __future__ import annotations

import re
from typing import Literal

from app.rag.llm import LlmMessage
from app.rag.pipeline import RagAnswer

MetaKind = Literal["last_question", "question_list", "last_answer"]

# 会话状态问题的共同特征：短。超过这个长度基本是在问业务（"上一个问题里提到的地址是多少"）
_MAX_LEN = 24

# 尾部的语气词与标点：识别前先剥掉，避免每写一条正则都要考虑"呢/啊/？/。"
_TAIL = r"[呢啊呀吧]?[。！!？?～~…，, ]*$"

_LIST_RE = re.compile(
    r"^(我|你|咱们|我们)?(都|一共|总共|到现在|目前)?"
    r"(问|提)(过|了)(哪些|什么|几个|多少(个)?)(问题|提问)?" + _TAIL
)

_LAST_Q_RE = re.compile(
    r"^(那|那么|所以)?(我|我的)?"
    r"(刚才|刚刚|刚|上一条|上一句|上一个|上个|前一个|前面|上一轮)"
    r"(的|那个)?(问题|提问|问句)?"
    r"((问|说|提)(了|过)?)?(的)?"
    r"(是|为|叫)?(什么|啥|哪一个|哪一条|哪个)?(问题|提问)?(来着)?" + _TAIL
)

_LAST_A_RE = re.compile(
    r"^(那|那么|所以)?(你|你的)?"
    r"(刚才|刚刚|刚|上一条|上一句|上一个|上个|前一个|前面|上一轮)"
    r"(的|那个)?(回答|答案|回复|结论)"
    r"((说|答)(了|过)?)?(的)?(是|为)?(什么|啥|哪一个)?(来着)?" + _TAIL
)

_NO_RETRIEVAL_NOTE = "这条问的是对话本身，答案取自本会话历史，没有检索资料，所以没有引用出处"


def _normalize(question: str) -> str:
    """去空白 + 全角标点归一：用户手打的问题里空格和问号经常混用。"""
    text = re.sub(r"\s+", "", question or "")
    return text.replace("？", "?").replace("！", "!").replace("：", ":")


def detect(question: str) -> MetaKind | None:
    """识别会话状态类提问；不是就返回 None，交给正常的 RAG 链路。"""
    text = _normalize(question)
    if not text or len(text) > _MAX_LEN:
        return None
    if _LIST_RE.fullmatch(text):
        return "question_list"
    if _LAST_Q_RE.fullmatch(text):
        return "last_question"
    if _LAST_A_RE.fullmatch(text):
        return "last_answer"
    return None


def _short(text: str, limit: int = 60) -> str:
    one_line = re.sub(r"\s+", " ", text or "").strip()
    return one_line if len(one_line) <= limit else one_line[:limit] + "…"


def _user_questions(history: list[LlmMessage] | None) -> list[str]:
    """历史里的用户提问，按时间正序——`_build_history` 已经排好序，这里只做过滤。"""
    out: list[str] = []
    for item in history or []:
        if item.get("role") == "user" and (item.get("content") or "").strip():
            out.append(item["content"])
    return out


def _last_assistant(history: list[LlmMessage] | None) -> str:
    for item in reversed(history or []):
        if item.get("role") == "assistant" and (item.get("content") or "").strip():
            return item["content"]
    return ""


def compose(kind: MetaKind, history: list[LlmMessage] | None) -> RagAnswer:
    """把历史事实拼成回答。取不到就直说"这是第一轮"，不编造。"""
    questions = _user_questions(history)

    if kind == "question_list":
        if not questions:
            text = "这是本会话的第一个问题，前面还没有提问记录。"
        else:
            shown = questions[-10:]
            lines = [f"{i}. {_short(q)}" for i, q in enumerate(shown, start=1)]
            head = f"本会话你一共问了 {len(questions)} 个问题"
            head += "（下面是最早的 10 个）" if len(questions) > len(shown) else ""
            text = head + "：\n\n" + "\n".join(lines)
    elif kind == "last_answer":
        answer = _last_assistant(history)
        if not answer:
            text = "上一轮我还没有回答过，这是本会话的第一轮。"
        else:
            text = f"我上一条回答是：\n\n{_short(answer, 200)}"
    else:  # last_question
        if not questions:
            text = "这是本会话的第一个问题，还没有「上一个问题」。"
        else:
            text = f"你上一个问题是：「{_short(questions[-1])}」。"

    return RagAnswer(
        answer=text,
        citations=[],
        # 事实来自本会话历史，不存在"资料不足"或"编造引用"的问题
        grounded=True,
        insufficient=False,
        model="",
        provider="-",
        note=_NO_RETRIEVAL_NOTE,
    )


def answer(question: str, history: list[LlmMessage] | None) -> RagAnswer | None:
    """识别 + 组装一步到位：None 表示"不是会话状态问题，照常走 RAG"。"""
    kind = detect(question)
    if kind is None:
        return None
    return compose(kind, history)
