"""RAG 问答链路：检索结果 → 上下文组装 → 提示词 → 模型 → 引用解析。

## 职责边界

检索由 `KbService.search` 完成（它是知识库域的事），本模块只负责**从命中片段到回答**：
组装上下文、约束模型、把 `[n]` 解析回真实片段。这样评估页可以直接对同一批 hits
复用生成逻辑，也可以只跑检索、不跑模型——两者要能分开定位问题（R-04）。

## 资料不足的两道闸

1. **检索后判定**：Top-1 相似度低于 `rag_min_score` 或干脆没有命中 → 不调模型，
   直接回固定话术。理由是"模型手里没有可用依据时，任何生成都只有编造一种可能"，
   省一次调用也省掉一次幻觉风险。
2. **生成后判定**：模型自称"资料未覆盖"或整段没有任何有效编号 → 标记 grounded=False，
   落库留痕、页面提示人工核对。这一条不能反过来影响回答正文——已经生成的回答
   改一半会更糟，宁可原样展示 + 明确标注"引用不完整"。

## 引用编号为什么要校验

模型偶尔会编出 `[7]`（本次只给了 5 段）。这类编号直接丢弃，不做"就近映射"，
否则错位的引用比没有引用更难核对（R-06 要求引用可核对）。
"""

from __future__ import annotations

import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from app.core.config import settings
from app.rag.llm import LlmMessage, LlmReply, get_llm
from app.schemas.kb import KbSearchHit

SYSTEM_PROMPT_STANDARD = """你是企业 IT 服务台的内部知识助手，
只依据给定的【参考资料】回答同事的问题。

必须遵守：
1. 只能使用【参考资料】中的信息，不得引入资料外的常识、经验或推测。
2. 每个结论后面必须标注来源编号，格式如 [1] 或 [1][2]；编号只能取【参考资料】中已有的编号。
3. 若【参考资料】不足以回答，直接说明"现有资料未覆盖该问题"，并指出还缺什么信息；
   不得编造步骤、地址、电话、时限、审批人。
4. 先给结论（1~2 句），再给可执行的操作步骤（有序列表）。
5. 不要用"根据参考资料""以下是我的回答"这类开场套话，也不要在结尾写"如需帮助请联系"之类客套。
6. 用简体中文，控制在 400 字以内。"""

SYSTEM_PROMPT_CONCISE = """你是企业 IT 服务台的内部知识助手，只依据【参考资料】回答。

必须遵守：
1. 只使用资料中的信息，每个结论后标 [n]；编号只能取资料中已有的编号。
2. 资料不足直接说"现有资料未覆盖"，不得编造步骤、电话、时限、审批人。
3. 先一句话给结论，再最多 3 条编号步骤，每条不超过 25 字。
4. 不复述问题、不写开场套话与客套，用简体中文，全文不超过 150 字。"""

# 两套提示词模板：同一问题切换后，结构（详述 vs 三步）与篇幅应肉眼可辨。
# 模板只换 system 段，检索口径、引用校验、资料不足判定完全不变——
# 这样"模板对比"测的是表达差异，不会把检索差异误算成模板效果。
PROMPT_TEMPLATES: dict[str, dict[str, str]] = {
    "standard": {"label": "标准详解", "prompt": SYSTEM_PROMPT_STANDARD},
    "concise": {"label": "精简速答", "prompt": SYSTEM_PROMPT_CONCISE},
}

SYSTEM_PROMPT = SYSTEM_PROMPT_STANDARD  # 兼容旧引用

# 模型"承认没依据"的常见说法：用于生成后判定，不用于改写回答
_INSUFFICIENT_MARKERS = ("未覆盖", "没有相关", "资料不足", "未提及", "无法回答", "没有提到")

_CITE_RE = re.compile(r"\[(\d{1,2})\]")

# 存入 citations 的片段摘录长度：够核对结论，又不至于把整篇文档塞进消息 JSON
_EXCERPT_LEN = 300


@dataclass(slots=True)
class Citation:
    """一条引用：编号 + 可从库中反查到的那几个字段（存 ai_chat_message.citations）。"""

    no: int
    chunk_id: int
    document_id: int
    doc_name: str
    chunk_index: int
    page_no: int | None
    score: float
    label: str
    excerpt: str

    def to_dict(self) -> dict:
        return {
            "no": self.no,
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "doc_name": self.doc_name,
            "chunk_index": self.chunk_index,
            "page_no": self.page_no,
            "score": round(self.score, 4),
            "label": self.label,
            "excerpt": self.excerpt,
        }


@dataclass(slots=True)
class RagAnswer:
    answer: str
    citations: list[Citation] = field(default_factory=list)
    grounded: bool = False
    insufficient: bool = False
    model: str = ""
    provider: str = ""
    token_in: int = 0
    token_out: int = 0
    cost_ms: int = 0
    note: str | None = None


def is_insufficient(hits: list[KbSearchHit], min_score: float | None = None) -> bool:
    """资料是否不足以回答：无命中，或候选里最高的余弦低于阈值。

    看"最高的那条"而不是"第一条"：混合检索/重排会改排序，重排模型完全可能把一条
    余弦 0.55 的片段排到余弦 0.42 的片段后面（它看的是问题与片段的交互，不是纯语义距离）。
    如果只比 `hits[0].score`，"其实有资料"就会被判成"资料不足"——而阈值本身是余弦口径，
    就该拿候选里最好的余弦去比。向量模式下两者完全等价（已按余弦降序），所以历史
    评估结论不受影响。
    """
    if not hits:
        return True
    threshold = settings.rag_min_score if min_score is None else min_score
    return max(h.score for h in hits) < threshold


def insufficient_answer(hits: list[KbSearchHit], min_score: float | None = None) -> RagAnswer:
    """资料不足时的固定回答：明确说"没有"，并给出可执行的下一步。

    正文不带分数与阈值（同事看不懂也不关心），技术口径放 note，页面小字展示，
    评估与联调时能一眼看出是"没检索到"还是"检索到了但分数不够"。
    """
    threshold = settings.rag_min_score if min_score is None else min_score
    top = f"{max(h.score for h in hits):.2f}" if hits else "无命中"
    return RagAnswer(
        answer=(
            "现有资料未覆盖这个问题，我不能凭猜测回答。"
            "建议补充相关制度或操作文档到知识库后重试，或提交工单由二线处理。"
        ),
        citations=[],
        grounded=False,
        insufficient=True,
        note=f"检索最高相似度 {top}，低于判定阈值 {threshold:.2f}；未调用大模型，避免编造出处",
    )


def build_context(hits: list[KbSearchHit]) -> str:
    """上下文：编号 + 出处 + 相关度 + 正文。编号顺序即模型可引用的编号。"""
    blocks: list[str] = []
    for i, hit in enumerate(hits, start=1):
        blocks.append(f"[{i}] 出处：{hit.citation}（相关度 {hit.score:.2f}）\n{hit.content}")
    return "\n\n".join(blocks)


def strip_citations(text: str | None) -> str:
    """去掉历史回答里的 [n]：历史编号与当前编号不是同一套，留着会让模型跟着错引。"""
    if not text:
        return ""
    return _CITE_RE.sub("", text).strip()


def compose_messages(
    question: str,
    hits: list[KbSearchHit],
    history: list[LlmMessage] | None = None,
    template: str = "standard",
) -> list[LlmMessage]:
    """system（模板 + 资料）+ 历史轮次 + 本轮问题。"""
    system = PROMPT_TEMPLATES.get(template, PROMPT_TEMPLATES["standard"])["prompt"]
    messages: list[LlmMessage] = [
        {"role": "system", "content": system},
        {
            "role": "system",
            "content": "【参考资料】\n" + build_context(hits),
        },
    ]
    for item in history or []:
        content = item.get("content") or ""
        if item.get("role") == "assistant":
            content = strip_citations(content)
        if content:
            messages.append({"role": item["role"], "content": content})
    messages.append({"role": "user", "content": question})
    return messages


def parse_citations(text: str, hits: list[KbSearchHit]) -> list[Citation]:
    """把回答里的 [n] 解析成引用列表：编号越界丢弃，重复编号只留一条，按出现顺序。"""
    seen: set[int] = set()
    out: list[Citation] = []
    for raw in _CITE_RE.findall(text):
        no = int(raw)
        if no < 1 or no > len(hits) or no in seen:
            continue
        seen.add(no)
        hit = hits[no - 1]
        out.append(
            Citation(
                no=no,
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                doc_name=hit.doc_name,
                chunk_index=hit.chunk_index,
                page_no=hit.page_no,
                score=hit.score,
                label=hit.citation,
                excerpt=hit.content[:_EXCERPT_LEN],
            )
        )
    return out


def _claims_insufficient(text: str) -> bool:
    return any(marker in text for marker in _INSUFFICIENT_MARKERS)


def _clean_reply(text: str) -> str:
    """清掉模型偶尔加在开头或结尾的 `/n` 残留。

    实测 qwen-plus 会用 `/n` 代替换行（一次性出现在首行），正文里的 `/n` 不能动
    （可能是路径），所以只处理开头连续的几个 —— 那是排版残留，不是内容。
    """
    out = text.strip()
    while out.startswith("/n"):
        out = out[2:].lstrip()
    return out


async def answer(
    question: str,
    hits: list[KbSearchHit],
    *,
    history: list[LlmMessage] | None = None,
    model: str | None = None,
    min_score: float | None = None,
    template: str = "standard",
) -> RagAnswer:
    """走完生成段：资料不足直接短路；否则组装提示词、调用模型、解析引用。"""
    if is_insufficient(hits, min_score):
        return insufficient_answer(hits, min_score)

    started = time.perf_counter()
    llm = get_llm()
    reply = await llm.chat(
        compose_messages(question, hits, history, template=template), model=model
    )
    return _build_answer(_clean_reply(reply.content), hits, reply, started)


async def answer_stream(
    question: str,
    hits: list[KbSearchHit],
    *,
    history: list[LlmMessage] | None = None,
    model: str | None = None,
    min_score: float | None = None,
    template: str = "standard",
) -> AsyncIterator[str | RagAnswer]:
    """流式生成：先逐块 yield 正文增量，最后一项 yield RagAnswer（引用/口径/用量）。

    资料不足时只 yield 固定话术和对应 RagAnswer，不调模型——这条闸与非流式完全一致，
    不能因为开了流式就让模型有机会编造。
    """
    if is_insufficient(hits, min_score):
        fixed = insufficient_answer(hits, min_score)
        yield fixed.answer
        yield fixed
        return

    started = time.perf_counter()
    llm = get_llm()
    pieces: list[str] = []
    reply: LlmReply | None = None
    async for item in llm.chat_stream(
        compose_messages(question, hits, history, template=template), model=model
    ):
        if isinstance(item, str):
            pieces.append(item)
            yield item
        else:
            reply = item
    if reply is None:
        reply = LlmReply(
            content="".join(pieces),
            model=model or "",
            provider="",
            token_in=0,
            token_out=0,
            cost_ms=int((time.perf_counter() - started) * 1000),
        )
    yield _build_answer(_clean_reply("".join(pieces)), hits, reply, started)


def _build_answer(
    content: str, hits: list[KbSearchHit], reply: LlmReply, started: float
) -> RagAnswer:
    """非流式与流式共用的收尾：引用解析、 grounded 判定、耗时与用量落位。"""
    citations = parse_citations(content, hits)

    note: str | None = None
    grounded = bool(citations)
    if not content:
        note = "模型返回空内容，请重试"
    elif _claims_insufficient(content):
        # 模型自己说资料不够：以它为准，但保留正文原样，避免"改一半"式的自相矛盾
        grounded = False
        note = "模型判定现有资料不足以完整回答，请人工核对缺失内容"
    elif not citations:
        note = "回答未标注引用编号，结论需人工核对"

    return RagAnswer(
        answer=content,
        citations=citations,
        grounded=grounded,
        insufficient=False,
        model=reply.model,
        provider=reply.provider,
        token_in=reply.token_in,
        token_out=reply.token_out,
        cost_ms=int((time.perf_counter() - started) * 1000),
        note=note,
    )
