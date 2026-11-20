"""会话记忆窗口：同一会话内持续记忆，只按长度兜底。

## 口径（设计 3.11）

- **会话内持续记忆**：只要还在同一个会话里，之前问过什么就一直带着；新建会话即清零。
  会话就是记忆的边界，不是"最近 K 轮"——用户连着追问十轮，第十一轮仍该记得第一轮。
- **只用字符预算兜底**：`memory_max_chars` 不是"只记几轮"，而是"别把上下文塞满"。
  从最近往回累加，先截掉最早那几轮，并把它们的提问折算成一句提示——"更早聊过这个话题"
  不能凭空消失，否则用户会以为系统失忆；但早期结论也不能当成本轮依据。
- **`memory_turns > 0` 时退回"最近 K 轮"**：只用于演示对比（"限制记忆 vs 整会话记忆"）
  或排查上下文过长，不作为默认口径。

## 为什么按字符而不是按轮数

一轮问答的长度差两个数量级：一句"我在哪个组"和一段带 5 个步骤的排查过程。按轮数限制，
要么短问答浪费预算，要么长回答直接顶爆；按字符才能既保住"整会话"，又保证请求可发。
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from app.rag.llm import LlmMessage

# 每条消息除正文外的固定开销（role 字段、分隔符）：估算预算时按它加，避免只算正文
_MSG_OVERHEAD = 8


class _Msg(Protocol):
    role: str
    content: str | None


def build(
    rows: Iterable[_Msg],
    *,
    max_chars: int,
    max_turns: int = 0,
) -> tuple[list[LlmMessage], list[str]]:
    """把整会话消息切成"可注入的历史"，返回 (历史, 被截掉的用户提问)。

    `rows` 需按时间正序（`list_messages` / `all_messages` 都是正序）。
    只保留 user / assistant 且非空的消息：system 摘要等不是对话内容。
    """
    turns = [m for m in rows if m.role in ("user", "assistant") and (m.content or "").strip()]
    dropped_questions: list[str] = []
    if max_turns > 0 and len(turns) > max_turns * 2:
        cut = turns[: len(turns) - max_turns * 2]
        dropped_questions = [m.content or "" for m in cut if m.role == "user"]
        turns = turns[-max_turns * 2 :]
    if not turns:
        return [], dropped_questions

    start = len(turns)
    used = 0
    for idx in range(len(turns) - 1, -1, -1):
        cost = len(turns[idx].content or "") + _MSG_OVERHEAD
        # 最近一条无论多长都留着：它是本轮问题赖以成立的直接上文
        if used + cost > max_chars and start != len(turns):
            break
        used += cost
        start = idx

    kept: list[LlmMessage] = [
        {"role": m.role, "content": m.content or ""} for m in turns[start:]
    ]
    dropped_questions += [m.content or "" for m in turns[:start] if m.role == "user"]
    return kept, dropped_questions
