"""查询改写：把"不好检索的问题"变成"好检索的问题"。

两种改写解决的是**两个不同的病**，不要混在一起：

1. `rewrite_followup` —— 多轮追问的**指代消解**。
   "那 VPN 呢？" 单独拿去检索几乎必然跑偏（没有"那"指的是什么）。这里用会话上文
   把它补成独立问句（"公司 VPN 连不上怎么排查？"），只用于**检索**；生成阶段仍然
   把原始问题 + 历史一起给模型，避免改写引入的措辞变化污染回答。

2. `expand_queries` —— 单轮问句的**同义扩写**。
   评估集里"改写"类用例是同义提问（"笔记本开不了机" vs 文档里的"无法开机"）。
   扩写生成 2 条不同说法，分别检索后按片段取最高分合并，等价于把查询的"召回面"铺开。
   代价是多两次嵌入调用（毫秒级），不调模型生成，所以只花一次小 token 的改写成本。

## 三条硬约束

- **改写失败不影响检索**：超时/报错/胡言乱语一律退回原问句，note 里说明。改写是优化项，
  不是必经环节，不能让它成为新的故障点。
- **改写结果必须"像问句"**：长度 2~80 字、不含"改写""以下是"这类元话术。
  模型偶尔会把指令复述回来，这种输出比不改写更糟（检索一个没意义的句子）。
- **不做"答案式扩写"**：不让模型凭常识补充步骤/电话/时限，那等于把幻觉提前塞进检索。
  只允许换说法、补全主语、拆关键词。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.core.config import settings
from app.rag.llm import LlmMessage, get_llm

logger = logging.getLogger(__name__)

_REWRITE_PROMPT = """你是检索系统的查询改写器。根据对话上文，把用户这一轮的问题改写成
一个**可以独立检索**的完整问句。

规则：
1. 只补全代词与省略的主语/对象，不要回答问题、不要添加事实、不要补充步骤。
2. 保留原有的专有名词、型号、错误码、时间范围。
3. 如果原问题已经可以独立检索，原样输出。
4. 只输出改写后的问句本身，不要引号、不要解释、不要"改写为："这类前缀。
5. 不要超过 60 个字。"""

_EXPAND_PROMPT = """你是检索系统的查询扩写器。把用户问题改写成 {n} 条**不同说法**的检索问句，
用来提高召回：可以换同义词（"开不了机"↔"无法开机"）、补全省略的对象、拆出关键名词。

规则：
1. 不要回答问题，不要添加文档里才有的具体数字、地址、电话、时限。
2. 保留型号、错误码、专有名词。
3. 每条一行，只输出问句本身，不要编号、不要引号、不要解释。
4. 每条不超过 40 个字。"""

_META_PREFIX = re.compile(r"^(改写|扩写|检索问句|问句|查询|答案)(?:为|成|后)?[:：]")
_QUOTES = "\"'“”‘’《》「」【】"


@dataclass(slots=True)
class RewriteOutcome:
    text: str
    applied: bool
    note: str | None = None
    cost_ms: int = 0


def _clean_line(raw: str) -> str:
    """取第一行、剥掉引号/编号/元话术前缀——模型输出不干净是常态，不能靠它自觉。"""
    line = (raw or "").strip().splitlines()[0].strip() if (raw or "").strip() else ""
    line = line.strip(_QUOTES).strip()
    line = re.sub(r"^\d+[.、)）]\s*", "", line)
    line = _META_PREFIX.sub("", line).strip(_QUOTES).strip()
    # 前缀剥掉后可能又露出引号（"改写为：「…」"），所以再剥一遍：顺序敏感，不能合并成一次
    return line.strip(_QUOTES).strip()


def _plausible(text: str, original: str, *, max_len: int) -> bool:
    if not (2 <= len(text) <= max_len):
        return False
    if text == original:
        return False
    # 指令被复述回来的典型特征：出现"参考""资料""根据上文"等元词
    if any(word in text for word in ("参考资料", "根据上文", "对话上文", "检索系统")):
        return False
    return True


async def rewrite_followup(
    question: str,
    history: list[LlmMessage] | None,
    *,
    model: str | None = None,
) -> RewriteOutcome:
    """多轮追问 → 独立问句。没有历史时不调用模型（省一次请求，也没有可消解的指代）。"""
    if not history or not settings.rag_rewrite_enabled:
        return RewriteOutcome(text=question, applied=False)

    # 只给最近两轮：更早的上下文对"这轮在问什么"没有帮助，反而让模型跑偏
    context: list[LlmMessage] = [
        {"role": "system", "content": _REWRITE_PROMPT},
        *history[-4:],
        {"role": "user", "content": question},
    ]
    try:
        reply = await get_llm().chat(context, model=model, temperature=0.0, max_tokens=120)
    except Exception as exc:  # noqa: BLE001 - 改写失败不阻断检索
        logger.info("查询改写失败，使用原问句：%s", exc)
        return RewriteOutcome(text=question, applied=False, note="追问改写不可用，本次按原问句检索")

    text = _clean_line(reply.content)
    if not _plausible(text, question, max_len=80):
        return RewriteOutcome(
            text=question, applied=False, note="追问改写结果不可用，本次按原问句检索"
        )
    return RewriteOutcome(text=text, applied=True, cost_ms=reply.cost_ms)


async def expand_queries(
    question: str,
    *,
    model: str | None = None,
    n: int = 2,
) -> tuple[list[str], str | None]:
    """同义扩写：返回额外的检索问句（不含原问题）。失败返回 ([], note)。"""
    if not settings.rag_rewrite_enabled:
        return [], None
    messages: list[LlmMessage] = [
        {"role": "system", "content": _EXPAND_PROMPT.format(n=n)},
        {"role": "user", "content": question},
    ]
    try:
        reply = await get_llm().chat(messages, model=model, temperature=0.3, max_tokens=200)
    except Exception as exc:  # noqa: BLE001
        logger.info("查询扩写失败，仅用原问句：%s", exc)
        return [], "查询扩写不可用，本次仅用原问句检索"

    out: list[str] = []
    for line in (reply.content or "").splitlines():
        text = _clean_line(line)
        if _plausible(text, question, max_len=50) and text not in out:
            out.append(text)
        if len(out) >= n:
            break
    if not out:
        return [], "查询扩写结果不可用，本次仅用原问句检索"
    return out, None
