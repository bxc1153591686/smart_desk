"""大模型调用：文本对话（问答、评估共用一套）。

## 为什么直连 OpenAI 兼容接口，不引 langchain

阶段一要的是"可解释的最小链路"：拼 messages → POST → 取 content。langchain 的
callback/tool/agent 抽象在这个阶段全是额外的心智负担，而 LangSmith 追踪到阶段三才接，
届时用 SDK 包一层即可，不必现在把依赖绑死在某个编排框架上。

## 为什么不做流式（SSE）

流式会让"引用标注"变成半截状态：模型吐到一半时还不能确定最终用了哪几段资料，
落库要么写半截回答、要么再补一次更新，而 ai_chat_message 设计成只增不改。
阶段一一次回答 2~4 秒，前端给等待态即可；流式留到有真实体验诉求时再改。

## 为什么 429 要单独提示

评估一次跑 10 条用例，最容易被限流。把它和"密钥错/网络断"混成一句"模型调用失败"，
排查时得翻日志才知道是等一等就好，还是得换 key。
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import settings
from app.core.exceptions import BizException, ErrorCode

logger = logging.getLogger(__name__)

# 消息体不是纯 str→str：带工具调用时 assistant 消息有 tool_calls 数组、tool 消息有 tool_call_id
LlmMessage = dict[str, Any]


def _parse_args(raw: str | None) -> dict[str, Any]:
    """工具入参 JSON 解析：坏 JSON 不抛错，包成 `_raw` 交给工具层拒绝。"""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"_raw": raw[:500]}
    return parsed if isinstance(parsed, dict) else {"_value": parsed}


@dataclass(slots=True)
class LlmReply:
    """一次对话的返回值：正文 + 用量 + 耗时，全部要落 ai_exec_record。"""

    content: str
    model: str
    provider: str
    token_in: int
    token_out: int
    cost_ms: int


@dataclass(slots=True)
class ToolCall:
    """模型请求的一次工具调用。

    arguments 已解析成 dict；解析失败时塞进 `_raw` 而不是抛错——模型偶发会输出
    带尾逗号的 JSON，直接失败会让整轮运行白跑，把原文交给工具层报"参数不合法"更可控。
    """

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class LlmToolReply:
    content: str
    tool_calls: list[ToolCall]
    model: str
    provider: str
    token_in: int
    token_out: int
    cost_ms: int


class LlmClient(Protocol):
    name: str

    async def chat(
        self,
        messages: list[LlmMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LlmReply: ...

    async def chat_with_tools(
        self,
        messages: list[LlmMessage],
        tools: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tool_choice: str = "auto",
    ) -> LlmToolReply: ...


class DashScopeLlm:
    """DashScope 兼容模式 /chat/completions，与 embedding 共用同一把 key 与 base_url。"""

    provider = "dashscope"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> None:
        if not api_key:
            raise BizException(
                ErrorCode.MODEL_CALL_FAILED, "未配置 DASHSCOPE_API_KEY，无法调用大模型", 500
            )
        self._key = api_key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout
        self.name = f"dashscope:{model}"

    async def _post(self, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """POST 一次并处理所有失败分支：超时 / 限流 / 非 200 / 空 choices。"""
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(
                    self._url,
                    headers={"Authorization": f"Bearer {self._key}"},
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise BizException(
                ErrorCode.MODEL_CALL_FAILED, f"模型响应超时（{self._timeout:.0f}s），请重试", 504
            ) from exc
        except httpx.HTTPError as exc:
            raise BizException(ErrorCode.MODEL_CALL_FAILED, f"模型请求失败：{exc}", 502) from exc

        if resp.status_code == 429:
            raise BizException(ErrorCode.MODEL_CALL_FAILED, "模型调用频率超限，请稍后重试", 429)
        if resp.status_code != 200:
            # 不整段回吐响应体：可能带账号信息，只留前 200 字便于定位
            raise BizException(
                ErrorCode.MODEL_CALL_FAILED,
                f"模型服务返回 {resp.status_code}：{resp.text[:200]}",
                502,
            )

        body = resp.json()
        if not (body.get("choices") or []):
            raise BizException(ErrorCode.MODEL_CALL_FAILED, "模型返回为空，请重试", 502)
        return body, int((time.perf_counter() - started) * 1000)

    async def chat(
        self,
        messages: list[LlmMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LlmReply:
        payload = {
            "model": model or self._model,
            "messages": messages,
            "temperature": self._temperature if temperature is None else temperature,
            "max_tokens": self._max_tokens if max_tokens is None else max_tokens,
        }
        body, cost_ms = await self._post(payload)
        choice = body["choices"][0]
        content = (choice.get("message") or {}).get("content") or ""
        usage = body.get("usage") or {}
        return LlmReply(
            content=content.strip(),
            model=body.get("model") or payload["model"],
            provider=self.provider,
            token_in=int(usage.get("prompt_tokens") or 0),
            token_out=int(usage.get("completion_tokens") or 0),
            cost_ms=cost_ms,
        )

    async def chat_with_tools(
        self,
        messages: list[LlmMessage],
        tools: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tool_choice: str = "auto",
    ) -> LlmToolReply:
        """带工具的一轮：模型要么给正文，要么给 tool_calls（可能同时给）。

        不做"并行工具调用合并"：服务台场景的工具是串行依赖的（先查工单再归并），
        并行只会让 reason 与顺序失真，trace 也更难读。
        """
        payload: dict[str, Any] = {
            "model": model or self._model,
            "messages": messages,
            "temperature": self._temperature if temperature is None else temperature,
            "max_tokens": self._max_tokens if max_tokens is None else max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice
        body, cost_ms = await self._post(payload)
        choice = body["choices"][0]
        message = choice.get("message") or {}
        usage = body.get("usage") or {}
        calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = raw.get("function") or {}
            calls.append(
                ToolCall(
                    id=raw.get("id") or f"call_{len(calls)}",
                    name=fn.get("name") or "",
                    arguments=_parse_args(fn.get("arguments")),
                )
            )
        return LlmToolReply(
            content=(message.get("content") or "").strip(),
            tool_calls=calls,
            model=body.get("model") or payload["model"],
            provider=self.provider,
            token_in=int(usage.get("prompt_tokens") or 0),
            token_out=int(usage.get("completion_tokens") or 0),
            cost_ms=cost_ms,
        )


class StubLlm:
    """测试替身：回显"资料编号"，用来验证引用解析与落库，不验证回答质量。"""

    provider = "stub"
    name = "stub"

    def __init__(self) -> None:
        if settings.app_env != "test":
            raise BizException(
                ErrorCode.MODEL_CALL_FAILED, "stub 大模型只允许在 APP_ENV=test 下使用", 500
            )

    async def chat(
        self,
        messages: list[LlmMessage],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LlmReply:
        question = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        return LlmReply(
            content=f"[stub] 针对「{question[:20]}」的占位回答，依据资料 [1]。",
            model="stub",
            provider=self.provider,
            token_in=len(question),
            token_out=20,
            cost_ms=1,
        )

    async def chat_with_tools(
        self,
        messages: list[LlmMessage],
        tools: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        tool_choice: str = "auto",
    ) -> LlmToolReply:
        """测试替身：第一轮固定调第一个工具，第二轮把工具结果当回答返回。

        这样 test 里能稳定覆盖"调用→观察→收口"的完整循环，又不依赖外网。
        """
        seen_tool = any(m.get("role") == "tool" for m in messages)
        question = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        if tools and not seen_tool:
            name = tools[0]["function"]["name"]
            return LlmToolReply(
                content="",
                tool_calls=[
                    ToolCall(
                        id="call_stub_1",
                        name=name,
                        arguments={"query": question[:30], "reason": "stub 固定先检索"},
                    )
                ],
                model="stub",
                provider=self.provider,
                token_in=len(question),
                token_out=10,
                cost_ms=1,
            )
        tool_out = next(
            (m.get("content") or "" for m in reversed(messages) if m.get("role") == "tool"), ""
        )
        return LlmToolReply(
            content=f"[stub] 已调用工具并收口：{tool_out[:40]}",
            tool_calls=[],
            model="stub",
            provider=self.provider,
            token_in=len(question),
            token_out=20,
            cost_ms=1,
        )


_llm: LlmClient | None = None


def get_llm() -> LlmClient:
    """单例：httpx 每次新建连接池没必要，且配置解析只做一次。"""
    global _llm  # noqa: PLW0603 - 进程级单例，与 get_embedder 同思路
    if _llm is not None:
        return _llm
    if settings.llm_provider == "stub":
        _llm = StubLlm()
    else:
        _llm = DashScopeLlm(
            api_key=settings.dashscope_api_key,
            base_url=settings.dashscope_base_url,
            model=settings.llm_model,
            temperature=settings.llm_temperature,
            max_tokens=settings.llm_max_tokens,
            timeout=settings.llm_timeout,
        )
    logger.info("llm provider=%s model=%s", _llm.provider, settings.llm_model)
    return _llm


def reset_llm() -> None:
    """测试用：切换 provider 后强制重建。"""
    global _llm  # noqa: PLW0603
    _llm = None
