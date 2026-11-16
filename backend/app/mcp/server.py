"""MCP Server：把 `ticket_query` / `faq_propose` 两个工具从进程内函数拆成独立服务。

## 为什么要拆（而不是"能跑就行"）

这两个工具是**跨系统**的：工单台账与 FAQ 库将来会由别的系统提供，智能体不该知道
SQL 长什么样。MCP 给的正是一个稳定的协议边界——工具名、参数、返回结构固定，
换实现（换库、换服务、换成第三方工单系统）不影响智能体侧的任何代码。

## 身份怎么传（这里最容易被绕过，所以说清楚）

MCP 工具没有 HTTP 请求上下文，拿不到 token，所以参数里带 `actor_id`。这**不是**把鉴权
交给调用方：服务端会按 actor_id 从库里重新装配角色与权限码，再走与进程内完全相同的
三段校验（归属 → 权限 → 参数）。传一个 viewer 的 id 进来，照样会被 403 掉。

信任边界：MCP Server 只监听 127.0.0.1（默认），不对外暴露。真正的对外接口仍是 REST，
每个请求都带 JWT。谁能在内网直连 8765 端口，谁就能冒充任意 actor——这是本阶段的
已知边界，生产部署必须加 mTLS 或网络策略，不能只靠"没人知道端口"。

## 复用同一份 handler

工具实现**不在这里重写**，而是调用 `agents.tools.call_tool(via="inproc")`：
MCP 只是传输方式，业务语义（reason 必填、写工具不落库、错误文案）必须与进程内一致。
两边各写一份，早晚会出现"进程内能调通、MCP 调不通"的漂移。
"""

from __future__ import annotations

import argparse
import logging
from typing import Any

from mcp.server.mcpserver import MCPServer

from app.agents import tools as agent_tools
from app.core.config import settings
from app.core.deps import CurrentUser, SessionLocal
from app.repositories.role_repo import RoleRepository
from app.repositories.user_repo import UserRepository

logger = logging.getLogger(__name__)

mcp = MCPServer(
    "smartdesk-tools",
    instructions=(
        "智服台（企业 IT 服务台）的工具服务。ticket_query 查工单台账，faq_propose 提交 "
        "FAQ 候选草稿（需人工确认后才生效）。调用时必须传 actor_id 与 reason。"
    ),
)


async def _load_actor(actor_id: int) -> CurrentUser:
    """按 actor_id 重新装配身份：角色与权限码从库里取，不信调用方传来的任何权限声明。"""
    async with SessionLocal() as db:
        user = await UserRepository(db).get_by_id(actor_id)
        if user is None or user.is_deleted == 1 or user.status != 1:
            raise ValueError(f"actor {actor_id} 不存在或已停用")
        roles = RoleRepository(db)
        role = await roles.get_by_id(user.role_id)
        perms = await roles.permission_codes(user.role_id)
        return CurrentUser(
            id=user.id,
            username=user.username,
            name=user.name,
            role_code=role.code if role else "",
            perms=frozenset(perms),
        )


async def _run_tool(name: str, args: dict[str, Any], actor_id: int) -> dict[str, Any]:
    actor = await _load_actor(actor_id)
    async with SessionLocal() as db:
        result = await agent_tools.call_tool(
            name,
            args,
            agent_id="mcp",  # MCP 客户端本身就是一个"智能体"：只绑定被拆出去的这两个工具
            user=actor,
            db=db,
            via="inproc",  # 关键：服务端必须走进程内实现，否则会自己调自己形成环路
        )
    return {
        "ok": result.ok,
        "readonly": result.readonly,
        "need_confirm": result.need_confirm,
        "summary": result.summary,
        "data": result.data,
        "error": result.error,
    }


@mcp.tool(
    name="ticket_query",
    description=(
        "按关键词/专业组/状态/批次查工单台账，返回单号、标题、状态与最后回复摘要。"
        "关键词用最短业务词（「打印机」「VPN」），不要写整句或带楼层；0 条时去掉修饰词重试。"
    ),
)
async def ticket_query(
    actor_id: int,
    reason: str,
    keyword: str | None = None,
    group: str | None = None,
    status: str | None = None,
    batch_id: int | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """查工单台账（只读）。actor_id 决定权限，reason 会写进调用方的 trace。"""
    args = {
        "reason": reason,
        "keyword": keyword,
        "group": group,
        "status": status,
        "batch_id": batch_id,
        "limit": limit,
    }
    return await _run_tool(
        "ticket_query", {k: v for k, v in args.items() if v is not None}, actor_id
    )


@mcp.tool(
    name="faq_propose",
    description=(
        "提交一条 FAQ 候选草稿。写操作：只生成待人工确认的草稿，不直接生效、不直接入库。"
    ),
)
async def faq_propose(
    actor_id: int,
    reason: str,
    title: str,
    content: str,
    source_event_ids: list[int] | None = None,
) -> dict[str, Any]:
    """生成 FAQ 候选草稿（不落库）。确认动作只走 REST 的候选复核页。"""
    return await _run_tool(
        "faq_propose",
        {
            "reason": reason,
            "title": title,
            "content": content,
            "source_event_ids": source_event_ids or [],
        },
        actor_id,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="智服台 MCP 工具服务")
    parser.add_argument(
        "--transport", default="streamable-http", choices=["stdio", "streamable-http"]
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=settings.agent_mcp_port)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.transport == "stdio":
        mcp.run("stdio")
    else:
        logger.info("MCP 工具服务启动：http://%s:%s/mcp", args.host, args.port)
        mcp.run("streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
