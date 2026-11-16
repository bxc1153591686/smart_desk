"""MCP 工具服务的客户端：智能体运行时通过它调用拆出去的工具。

## 失败必须降级

MCP 服务没起、端口不通、协议版本不匹配——任何一种都不该让运行台"跑不动"。
本模块把这些情况收敛成"返回 None"，调用方退回进程内实现，并在结果摘要里
注明降级原因。降级要**可见**：悄悄换个实现继续跑，等于把部署问题藏起来。

## 为什么每次新建连接

streamable-http 是请求级的：一次 `call_tool` 一个会话，省掉长连接的失效重连逻辑。
本地回环上一个会话的建立成本在 50ms 量级，相对一次模型调用可以忽略。
真要在高并发下复用，先有量再说——过早引入连接池只会多一类"连接泄漏"的故障。
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)


async def call_remote_tool(
    name: str, arguments: dict[str, Any], *, actor_id: int
) -> dict[str, Any] | None:
    """调用 MCP 服务上的工具；不可用时返回 None（由调用方降级）。"""
    if not settings.agent_mcp_enabled:
        return None
    try:
        from mcp import ClientSession  # noqa: PLC0415 - 用不到 MCP 时不加载
        from mcp.client.streamable_http import streamable_http_client  # noqa: PLC0415
    except ImportError:  # pragma: no cover
        logger.warning("未安装 mcp 客户端，工具走进程内实现")
        return None

    payload = {**arguments, "actor_id": actor_id}
    try:
        # 2.x 返回的是 (read, write) 二元组，与 1.x 的三元组不同
        async with streamable_http_client(settings.agent_mcp_url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, payload)
    except Exception as exc:  # noqa: BLE001 - 传输层任何异常都只降级
        logger.warning("MCP 调用失败（%s），降级为进程内实现：%s", name, exc)
        return None

    return _to_dict(result)


def _to_dict(result: Any) -> dict[str, Any]:
    """把 MCP 的 CallToolResult 收敛成本项目的工具返回结构。

    优先取 structuredContent（SDK 会把 dict 返回值原样放进去）；
    退化时解析第一个 TextContent 的 JSON。两条路都不通就当调用失败。
    """
    # mcp 2.x 的字段是 snake_case（structured_content），1.x 是 structuredContent
    structured = getattr(result, "structured_content", None) or getattr(
        result, "structuredContent", None
    )
    if isinstance(structured, dict):
        return structured
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        if not text:
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {"ok": False, "error": "MCP 返回内容无法解析"}
