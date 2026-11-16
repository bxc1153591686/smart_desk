"""重排（rerank）：融合后的候选再让专门的排序模型打一次相关性。

## 为什么要单独一步

双塔向量检索是"问题与片段各自编码再算距离"，天然看不到两者的交互；
交叉编码器（reranker）把"问题+片段"拼在一起过模型，排序质量明显更好，代价是慢。
所以只在**候选池**（十几个）上跑，不对全库跑。

## 失败必须降级，不能阻断

重排是"锦上添花"：接口超时、限流、模型下线都不该让同事看不到答案。
本模块所有异常都收敛成 `None`，调用方保留融合顺序继续走，并在 note 里注明
"重排不可用，本次按融合排序"——降级要可见，不能偷偷降。

## DashScope 的接口与向量接口不是同一个域名

嵌入/对话走 compatible-mode（OpenAI 兼容），重排走原生 `/api/v1/services/rerank/...`，
入参是 `input.query + input.documents`，出参是 `output.results[].relevance_score`。
分两个客户端写，不要试图复用同一套 base_url。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

_RERANK_URL = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"


@dataclass(slots=True)
class RerankOutcome:
    # index 是在传入 documents 里的下标；scores 与之对齐
    order: list[int]
    scores: list[float]
    model: str
    cost_ms: int


async def rerank(
    query: str, documents: list[str], *, top_n: int | None = None
) -> RerankOutcome | None:
    """返回重排后的下标顺序；不可用时返回 None（调用方降级为融合顺序）。"""
    if settings.rag_rerank_provider == "none" or not documents:
        return None
    if not settings.dashscope_api_key:
        logger.info("未配置 DASHSCOPE_API_KEY，跳过重排")
        return None

    payload = {
        "model": settings.rag_rerank_model,
        "input": {"query": query, "documents": documents},
        "parameters": {
            "return_documents": False,
            "top_n": min(top_n or len(documents), len(documents)),
        },
    }
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=settings.rag_rerank_timeout) as client:
            resp = await client.post(
                _RERANK_URL,
                json=payload,
                headers={"Authorization": f"Bearer {settings.dashscope_api_key}"},
            )
        if resp.status_code != 200:
            # 不把响应体整段吐到日志（可能含请求原文），只留状态码与截断片段
            logger.warning("重排接口返回 %s：%s", resp.status_code, resp.text[:200])
            return None
        results = ((resp.json().get("output") or {}).get("results")) or []
        if not results:
            logger.warning("重排接口返回空结果")
            return None
        pairs = sorted(
            ((int(r.get("index", 0)), float(r.get("relevance_score", 0.0))) for r in results),
            key=lambda p: p[1],
            reverse=True,
        )
        return RerankOutcome(
            order=[idx for idx, _ in pairs],
            scores=[score for _, score in pairs],
            model=settings.rag_rerank_model,
            cost_ms=int((time.perf_counter() - started) * 1000),
        )
    except Exception as exc:  # noqa: BLE001 - 任何异常都只降级，不向上抛
        logger.warning("重排调用失败，降级为融合排序：%s", exc)
        return None
