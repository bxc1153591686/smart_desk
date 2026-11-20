"""工具契约：权限 → 参数 → handler 三段校验（agent_spec 的工具表）。

## 为什么 reason 必填

它不是给用户看的，是为了让 trace 里每一步都带"为什么调这个工具"。没有它，trace
只剩入参出参，回头看只能猜"当时为什么先查工单而不是先检索知识库"——而这恰恰是
评审会问的第一个问题。

## 为什么写工具不落库

`faq_propose` 只返回草稿 + `need_confirm`，真正写库只走 REST（POST /faq/candidates）。
"智能体能写"和"智能体能自动写"是两件事，后者是红线（A-05 / C-04）。写工具在这里
返回的是一份待确认的草稿，落库前必须有人点一次。

## MCP 的位置（阶段二已落地）

`deploy` 记录部署形态：`inproc` 是进程内函数，`mcp` 是已拆到 `app/mcp/server.py` 的
那两个（ticket_query / faq_propose）。传输开关是 `AGENT_TOOL_TRANSPORT`：
- `inproc`：直接调 handler（默认，链路最短，调试方便）；
- `mcp`：走 MCP 协议调独立服务，**失败自动降级为 inproc 并在摘要里注明**。

两条路的业务语义完全一致——服务端也调 `call_tool(via="inproc")`，不重写一份实现。
所以"编排页标注 MCP"和"实际走哪条路"是两件事，页面上分开显示，不合并成一句好看的话。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.exceptions import BizException, ErrorCode
from app.models.ticket import BizTicket
from app.repositories.dict_repo import DictRepository
from app.repositories.ticket_repo import TicketRepository
from app.services import ticket_rules
from app.services.faq_search import search_faq
from app.services.kb_service import KbService
from app.services.ticket_service import STATUS_LABEL

# 单个工具回给模型的正文上限：超了会挤掉真正的指令，也可能让下一轮直接超上下文
_MAX_CHARS = 1200


@dataclass(frozen=True, slots=True)
class Param:
    name: str
    type: str
    required: bool
    desc: str


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    label: str
    permission: str
    readonly: bool
    deploy: Literal["inproc", "mcp"]
    description: str
    params: tuple[Param, ...]

    def schema(self) -> dict[str, Any]:
        """OpenAI / DashScope 通用的 tools 结构。"""
        props: dict[str, Any] = {}
        for p in self.params:
            item: dict[str, Any] = {"type": p.type, "description": p.desc}
            if p.type == "array":
                item["items"] = {"type": "integer"}
            props[p.name] = item
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": [p.name for p in self.params if p.required],
                },
            },
        }

    def _deploy_label(self) -> str:
        """按**实际配置**标注，不按"设计上应该在哪"标注。

        阶段一这里写的是"MCP（阶段三接入）"；现在服务已经拆出去了，但传输开关默认仍是
        inproc。两种情况在页面上必须能分开看：一个是"没拆"，一个是"拆了但没走"。
        """
        if self.deploy == "inproc":
            return "进程内"
        if settings.agent_tool_transport == "mcp":
            return "MCP 服务"
        return "MCP 服务（未启用）"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "permission": self.permission,
            "readonly": self.readonly,
            "deploy": self.deploy,
            "deploy_label": self._deploy_label(),
            "description": self.description,
            "params": [
                {"name": p.name, "type": p.type, "required": p.required, "desc": p.desc}
                for p in self.params
            ],
        }


_REASON = Param("reason", "string", True, "为什么调用这个工具（一句话，写进 trace）")

TOOLS: dict[str, ToolSpec] = {
    "rag_search": ToolSpec(
        name="rag_search",
        label="知识库检索",
        permission="kb:chat",
        readonly=True,
        deploy="inproc",
        description="在企业知识库中检索与问题相关的片段，返回出处与相关度。涉及操作步骤、制度、时限时必须先查。",
        params=(
            Param("query", "string", True, "检索语句，用业务词而非口语"),
            Param("top_k", "integer", False, "返回片段数，默认 5，上限 8"),
            _REASON,
        ),
    ),
    "ticket_query": ToolSpec(
        name="ticket_query",
        label="工单台账查询",
        permission="ticket:query",
        readonly=True,
        deploy="mcp",
        description=(
            "按关键词/组/状态/批次查工单，返回单号、标题、状态与最后回复摘要。"
            "关键词用最短业务词（「打印机」「VPN」），不要写整句或带楼层；0 条时去掉修饰词重试。"
        ),
        params=(
            Param("keyword", "string", False, "标题或单号关键词，短词优先"),
            Param("group", "string", False, "专业组编码：desk/network/app/account/hardware"),
            Param(
                "status",
                "string",
                False,
                "状态：pending 待分派 / assigned 已分派 / processing 处理中 / "
                "pending_confirm 待报单员验收 / closed 已闭环；"
                "FAQ 整理只取 closed（验收有效才关单）",
            ),
            Param("batch_id", "integer", False, "批次 id"),
            Param("limit", "integer", False, "返回条数，默认 8，上限 20"),
            _REASON,
        ),
    ),
    "ticket_batch_group": ToolSpec(
        name="ticket_batch_group",
        label="同源批次检查",
        permission="ticket:query",
        readonly=True,
        deploy="inproc",
        description="扫描未分派工单，按「专业组+园区+标题关键词」找出可归并的同源组，返回组内单号。",
        params=(
            Param("max_groups", "integer", False, "返回组数，默认 5"),
            _REASON,
        ),
    ),
    "weather_query": ToolSpec(
        name="weather_query",
        label="园区天气（第三方 API）",
        permission="ticket:query",
        readonly=True,
        deploy="inproc",
        description=(
            "查询园区的实时天气与今日降水概率，数据来自外部气象 API。"
            "只用于外勤/上门类工单的安排参考：暴雨、高温时提醒带雨具或建议改约。"
            "不得据此改变推荐的组与处理人；调用失败按「无天气信息」继续，不要推测。"
        ),
        params=(
            Param("campus", "string", False, "园区：总部园区/东区园区/西区园区；不传返回三个园区"),
            _REASON,
        ),
    ),
    "faq_propose": ToolSpec(
        name="faq_propose",
        label="FAQ 候选提交",
        permission="faq:propose",
        readonly=False,
        deploy="mcp",
        description=(
            "提交一条 FAQ 候选草稿。写操作：只生成待人工确认的草稿，不直接生效、不直接入库。"
            "source_event_ids 必须取自 ticket_query 返回的 source_event_ids 字段，"
            "不得自行编造或留空。"
        ),
        params=(
            Param("title", "string", True, "条目标题：现象 + 对象"),
            Param("content", "string", True, "正文：现象/排查/处理/验证四段"),
            Param(
                "source_event_ids",
                "array",
                False,
                "来源事件 id，取自 ticket_query 的 source_event_ids 字段",
            ),
            _REASON,
        ),
    ),
    "builtin_stats": ToolSpec(
        name="builtin_stats",
        label="台账统计（内置）",
        permission="ticket:view",
        readonly=True,
        deploy="inproc",
        description="按状态与专业组统计工单量、权限类占比、待复核数。周报取数用，数字直接来自聚合查询。",
        params=(
            Param("days", "integer", False, "统计窗口（天），默认 7；只影响「近 N 天新增」口径"),
            _REASON,
        ),
    ),
}

# 工具 → 允许调用它的智能体（校验"声明的工具"与"实际调用"一致，防越界）
AGENT_TOOLS: dict[str, tuple[str, ...]] = {
    "dispatch": ("ticket_query", "rag_search", "ticket_batch_group", "weather_query"),
    "faq_draft": ("ticket_query", "rag_search", "faq_propose"),
    "rag_qa": ("rag_search",),
    "weekly": ("ticket_query", "rag_search", "builtin_stats"),
    "router": (),
    # MCP 服务端自身：只允许调用被拆出去的那两个工具（避免它顺手再调别的）
    "mcp": ("ticket_query", "faq_propose"),
}


@dataclass(slots=True)
class ToolResult:
    name: str
    readonly: bool
    ok: bool = True
    summary: str = ""
    data: Any = None
    need_confirm: bool = False
    error: str | None = None
    # 实际走的传输：inproc 进程内 / mcp 协议。/ 运行台按它显示，不按"配置里写了什么"显示
    transport: str = "inproc"

    def _deploy_label(self) -> str:
        """按**实际配置**标注，不按"设计上应该在哪"标注。

        阶段一这里写的是"MCP（阶段三接入）"；现在服务已经拆出去了，但传输开关默认仍是
        inproc。两种情况在页面上必须能分开看：一个是"没拆"，一个是"拆了但没走"。
        """
        if self.deploy == "inproc":
            return "进程内"
        if settings.agent_tool_transport == "mcp":
            return "MCP 服务"
        return "MCP 服务（未启用）"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "readonly": self.readonly,
            "ok": self.ok,
            "summary": self.summary,
            "need_confirm": self.need_confirm,
            "error": self.error,
            "transport": self.transport,
        }


async def call_tool(
    name: str,
    args: dict[str, Any],
    *,
    agent_id: str,
    user: CurrentUser,
    db: AsyncSession,
    via: Literal["auto", "inproc"] = "auto",
) -> ToolResult:
    """三段校验：工具是否属于该智能体 → 权限 → 参数（含 reason）→ 执行。

    `via="inproc"` 给 MCP 服务端用：它已经是远程调用的终点，再走一次 MCP 就会自己调自己。
    """
    spec = TOOLS.get(name)
    if spec is None:
        return ToolResult(name=name, readonly=True, ok=False, error=f"未注册的工具：{name}")

    if name not in AGENT_TOOLS.get(agent_id, ()):
        return ToolResult(
            name=name,
            readonly=spec.readonly,
            ok=False,
            error=f"智能体 {agent_id} 未绑定工具 {name}",
        )

    if not user.has(spec.permission):
        return ToolResult(
            name=name,
            readonly=spec.readonly,
            ok=False,
            error=f"缺少权限 {spec.permission}，本次调用被拒绝（工具调用同样受权限矩阵约束）",
        )

    if "_raw" in args:
        return ToolResult(
            name=name,
            readonly=spec.readonly,
            ok=False,
            error="工具入参不是合法 JSON，请重新输出参数",
        )

    missing = [
        p.name for p in spec.params if p.required and not str(args.get(p.name) or "").strip()
    ]
    if missing:
        # reason 单独说清楚：这是契约要求，不是"少填了个字段"
        if "reason" in missing:
            return ToolResult(
                name=name,
                readonly=spec.readonly,
                ok=False,
                error="调用被拒绝：缺少 reason。请说明为什么需要调用它（会写进 trace）",
            )
        return ToolResult(
            name=name,
            readonly=spec.readonly,
            ok=False,
            error=f"调用被拒绝：缺少必填参数 {', '.join(missing)}",
        )

    if not spec.readonly:
        # 写工具：产出待确认草稿，不落库（确认动作只在 REST）
        return ToolResult(
            name=name,
            readonly=False,
            ok=True,
            need_confirm=True,
            summary="已生成 FAQ 候选草稿，状态：待人工确认。未写入数据库。",
            data={
                "title": str(args.get("title") or "")[:120],
                "content": str(args.get("content") or "")[:_MAX_CHARS],
                "source_event_ids": args.get("source_event_ids") or [],
                "confirm_hint": "请在运行台草稿区点『提交为候选』，再由主管在候选复核页复核生效",
            },
        )

    # 传输分派放在参数校验之后：参数不合法时不必打一次网络请求再报同一个错
    degraded = False
    if via == "auto" and spec.deploy == "mcp" and settings.agent_tool_transport == "mcp":
        remote = await _call_via_mcp(name, args, spec, user)
        if remote is not None:
            return remote
        # 只有在"本该走 MCP"时才谈降级：服务没启用不算降级，那是正常配置
        degraded = settings.agent_mcp_enabled

    try:
        handler = _HANDLERS[name]
        result = await handler(args, user, db)
        if degraded:
            # 降级要写在结果里，让运行台的 span 与模型都看得见：不声不响换个实现，
            # 等于把"MCP 服务没起"这个部署问题藏起来。
            result.transport = "inproc"
            result.summary = f"{result.summary}（MCP 不可用，已降级为进程内实现）"
        return result
    except BizException as exc:
        return ToolResult(name=name, readonly=spec.readonly, ok=False, error=exc.msg)
    except Exception as exc:  # noqa: BLE001 - 工具失败要老实报"系统不可用"，不能装成功
        return ToolResult(
            name=name,
            readonly=spec.readonly,
            ok=False,
            error=f"系统不可用：{type(exc).__name__}",
        )


async def _call_via_mcp(
    name: str, args: dict[str, Any], spec: ToolSpec, user: CurrentUser
) -> ToolResult | None:
    """走 MCP 调远端工具。返回 None 表示降级，由调用方继续用进程内实现。

    降级写进 summary 而不是 error：工具实际**成功了**，只是没走协议那一段。
    把降级记成错误会让运行台显示一片红，掩盖真正需要处理的失败。
    """
    from app.mcp.client import call_remote_tool  # 延迟 import：不配 MCP 时不加载 SDK

    payload = await call_remote_tool(name, dict(args), actor_id=user.id)
    if payload is None:
        return None
    summary = str(payload.get("summary") or "")
    if not payload.get("ok", False):
        return ToolResult(
            name=name,
            readonly=spec.readonly,
            ok=False,
            error=str(payload.get("error") or "MCP 工具调用失败"),
        )
    return ToolResult(
        name=name,
        readonly=bool(payload.get("readonly", spec.readonly)),
        ok=True,
        summary=summary,
        data=payload.get("data"),
        need_confirm=bool(payload.get("need_confirm")),
        transport="mcp",
    )


# ---------------------------------------------------------------- handlers
async def _rag_search(args: dict[str, Any], _user: CurrentUser, db: AsyncSession) -> ToolResult:
    top_k = min(int(args.get("top_k") or 5), 8)
    query = str(args["query"]).strip()
    out = await KbService(db).search(query, top_k, None)
    faq_hits = await search_faq(query, db, top_k)
    if faq_hits:
        out.hits = sorted([*out.hits, *faq_hits], key=lambda h: h.score, reverse=True)[:top_k]
    # 与 /chat/ask 的 pipeline 用同一道闸：KbService.search 只返回 Top-K，
    # 低分片段也算 hits。此前工具直接把 0.3 分的片段标成 [1] 依据喂给模型，
    # 模型会拿它写分派推荐/FAQ 草稿，而同一问题走问答页会得到"资料不足"。
    min_score = settings.rag_min_score
    hits = [h for h in out.hits if h.score >= min_score]
    if not hits:
        top = round(out.hits[0].score, 3) if out.hits else None
        return ToolResult(
            name="rag_search",
            readonly=True,
            summary=(
                f"资料不足：检索片段最高相似度 {top}，低于阈值 {min_score:.2f}。"
                "不得据此作答，请按知识库未覆盖回答。"
            ),
            data={"top_score": top, "hits": [], "raw_hit_count": len(out.hits)},
        )
    lines = [
        f"[{i}] {h.doc_name} #{h.chunk_index}（{h.score:.2f}）{h.content[:200]}"
        for i, h in enumerate(hits, start=1)
    ]
    summary = "\n".join(lines)[:_MAX_CHARS]
    return ToolResult(
        name="rag_search",
        readonly=True,
        summary=summary,
        data={
            "top_score": round(hits[0].score, 3),
            "hits": [
                {
                    "no": i,
                    "doc_name": h.doc_name,
                    "chunk_index": h.chunk_index,
                    "score": round(h.score, 3),
                    "excerpt": h.content[:160],
                }
                for i, h in enumerate(hits, start=1)
            ],
        },
    )


async def _ticket_query(args: dict[str, Any], _user: CurrentUser, db: AsyncSession) -> ToolResult:
    limit = min(int(args.get("limit") or 8), 20)
    keyword = str(args["keyword"]).strip() if args.get("keyword") else None
    repo = TicketRepository(db)
    filters: dict[str, Any] = {
        "offset": 0,
        "limit": limit,
        "group_code": (str(args["group"]).strip() if args.get("group") else None),
        "status": (str(args["status"]).strip() if args.get("status") else None),
        "batch_id": (int(args["batch_id"]) if args.get("batch_id") else None),
    }
    rows, total = await repo.list_page(keyword=keyword, **filters)

    # 整串没命中就按词 OR 再查一次："打印机 脱机" 这种组合整串 LIKE 必然 0 条，
    # 而用户真正想问的是"打印机"。这是召回问题，不是模型错。
    if total == 0 and keyword:
        words = [w for w in re.split(r"[\s,，、/]+", keyword) if len(w) >= 2]
        if len(words) > 1:
            rows, total = await repo.list_page(keywords=words, **filters)

    groups = {
        d.dict_key: d.dict_value for d in await DictRepository(db).list_by_type("ticket_group")
    }
    ticket_ids = [t.id for t in rows]
    replies = await repo.reply_summaries(ticket_ids)
    # 带出可溯源的事件 id：faq_propose 的 source_event_ids 必须引用真实事件，
    # 否则模型无从得知事件 id，只能留空 → 候选页"来源事件 0 条"。
    source_events = await repo.faq_source_event_ids(ticket_ids)

    def group_label(code: str) -> str:
        return ticket_rules.GROUP_LABEL.get(code, groups.get(code, code))

    lines = [
        f"{t.ticket_no}｜{t.title}｜{group_label(t.group_code)}"
        f"｜{STATUS_LABEL.get(t.status, t.status)}{'｜权限类' if t.is_permission else ''}"
        f"｜{(replies.get(t.id) or '无回复')[:60]}"
        f"｜来源事件={source_events.get(t.id, [])}"
        for t in rows
    ]
    if total == 0:
        # 零命中时最忌讳"换词猜"：trace 里能看到模型连试 投影/会议室/显示/投影仪/信号 五个词，
        # 每次 0 张，白烧 5 次工具调用和 20 秒。这里直接给结论与下一步，而不是只教它换词——
        # 库里本来就没有同类工单时，换到第几个词都一样。
        summary = (
            f"命中 0 张（关键词：{keyword or '无'}）。本库只有 IT 服务台历史工单，"
            "命中 0 通常代表没有同类记录，不是关键词不对："
            "最多再换一次更短的业务词（如「打印机」「VPN」「共享盘」），"
            "仍为 0 就直接按知识库作答，并说明「近期无同类工单」。"
        )
    else:
        summary = f"命中 {total} 张，返回 {len(rows)} 张：\n" + "\n".join(lines)
    return ToolResult(
        name="ticket_query",
        readonly=True,
        summary=summary[:_MAX_CHARS],
        data={
            "total": total,
            "items": [
                {
                    "ticket_no": t.ticket_no,
                    "title": t.title,
                    "group": ticket_rules.GROUP_LABEL.get(
                        t.group_code, groups.get(t.group_code, t.group_code)
                    ),
                    "status": STATUS_LABEL.get(t.status, t.status),
                    "is_permission": t.is_permission,
                    "reply": (replies.get(t.id) or "")[:120],
                    "source_event_ids": source_events.get(t.id, []),
                }
                for t in rows
            ],
        },
    )


async def _ticket_batch_group(
    args: dict[str, Any], _user: CurrentUser, db: AsyncSession
) -> ToolResult:
    max_groups = min(int(args.get("max_groups") or 5), 10)
    repo = TicketRepository(db)
    pending = await repo.pending_without_batch()
    buckets: dict[str, list] = {}
    for t in pending:
        if t.is_permission == 1:
            continue  # 权限类逐单处理，红线：不参与合并
        # 未定组单不参与归并：与 TicketService.scan_batches 同口径，定组后再扫
        if t.group_code == ticket_rules.UNASSIGNED:
            continue
        sig = ticket_rules.source_signature(t.group_code, t.reporter_campus, t.title)
        buckets.setdefault(sig, []).append(t)

    groups = {
        d.dict_key: d.dict_value for d in await DictRepository(db).list_by_type("ticket_group")
    }
    found = [(sig, ts) for sig, ts in buckets.items() if len(ts) >= 2][:max_groups]
    if not found:
        return ToolResult(
            name="ticket_batch_group",
            readonly=True,
            summary="当前没有可归并的同源工单（同组+同园区+同标题关键词且至少 2 张）",
            data={"groups": []},
        )
    lines = [
        f"{groups.get(ts[0].group_code, ts[0].group_code)}/{ts[0].reporter_campus or '未知园区'}"
        f"：{len(ts)} 张 —— " + "、".join(t.ticket_no for t in ts)
        for _, ts in found
    ]
    return ToolResult(
        name="ticket_batch_group",
        readonly=True,
        summary="\n".join(lines)[:_MAX_CHARS],
        data={
            "groups": [
                {
                    "group": ticket_rules.GROUP_LABEL.get(
                        ts[0].group_code, groups.get(ts[0].group_code, ts[0].group_code)
                    ),
                    "campus": ts[0].reporter_campus,
                    "count": len(ts),
                    "ticket_nos": [t.ticket_no for t in ts],
                }
                for _, ts in found
            ]
        },
    )


# 园区 → (编码, 纬度, 经度)。三个园区按同城三片取点，换城市只改这张表；
# 缺的园区不猜坐标，直接让模型别传 campus 走全量查询。
_CAMPUS_GEO: dict[str, tuple[str, float, float]] = {
    "总部园区": ("HQ", 31.2304, 121.4737),
    "东区园区": ("EAST", 31.2837, 121.5490),
    "西区园区": ("WEST", 31.2200, 121.3500),
}

# WMO 天气码 → 中文。只列服务台会讲到的档位，未命中给码值，不编描述。
_WMO_TEXT: dict[int, str] = {
    0: "晴",
    1: "少云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "雾凇",
    51: "小毛雨",
    53: "毛毛雨",
    55: "密集毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    80: "阵雨",
    81: "强阵雨",
    82: "暴雨",
    95: "雷阵雨",
    96: "雷阵雨伴冰雹",
    99: "强雷暴伴冰雹",
}


async def _weather_api(params: dict[str, Any]) -> Any:
    """调外部气象接口。

    单独抽出来是为了测试能整体替身：不必伪造 httpx 的异步上下文管理器，
    也不会因为测试里忘了关连接而报 "coroutine was never awaited"。
    """
    async with httpx.AsyncClient(timeout=settings.weather_timeout) as client:
        resp = await client.get(settings.weather_api_base, params=params)
        resp.raise_for_status()
        return resp.json()


def _weather_down(reason: str) -> ToolResult:
    """外部服务不可用时按"没有这条信息"处理，不把分派带停。

    这里返回 ok=False + 明确原因，而不是编一条天气：工具失败必须能被看见，
    否则模型会拿凭空来的"晴，25℃"去建议改约，而实际根本没查到。
    """
    return ToolResult(
        name="weather_query",
        readonly=True,
        ok=False,
        error=(
            f"外部天气服务不可用（{reason}）。本次不提供天气信息："
            "继续按工单与历史分派，不要推测天气，也不要据此建议改约"
        ),
    )


def _weather_advice(precip_prob: float | None, tmax: float | None) -> str:
    """把数值翻成一句可执行提示。规则写死在代码里，不让模型自由发挥。"""
    if precip_prob is not None and precip_prob >= 60:
        return "降水概率高，外勤建议带雨具，设备上门做好防潮"
    if tmax is not None and tmax >= 33:
        return "高温，户外作业避开正午，外勤注意防暑"
    if tmax is not None and tmax <= 0:
        return "低温，注意设备电池与管路防冻"
    return "天气对上门影响不大"


async def _weather_query(args: dict[str, Any], _user: CurrentUser, _db: AsyncSession) -> ToolResult:
    campus = str(args.get("campus") or "").strip()
    if campus and campus not in _CAMPUS_GEO:
        # 园区对不上时不猜坐标：让模型改成不传 campus，比自己映射一个更不容易错
        return ToolResult(
            name="weather_query",
            readonly=True,
            ok=False,
            error=(
                f"未知园区：{campus}。可选：{'、'.join(_CAMPUS_GEO)}；"
                "园区不在其中时不要传 campus（按全园区查询）"
            ),
        )

    targets = [campus] if campus else list(_CAMPUS_GEO)
    params: dict[str, Any] = {
        "latitude": ",".join(str(_CAMPUS_GEO[c][1]) for c in targets),
        "longitude": ",".join(str(_CAMPUS_GEO[c][2]) for c in targets),
        "current": "temperature_2m,precipitation,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "forecast_days": 1,
        "timezone": "Asia/Shanghai",
    }
    try:
        raw = await _weather_api(params)
    except httpx.TimeoutException:
        return _weather_down("超时")
    except httpx.HTTPStatusError as exc:
        return _weather_down(f"HTTP {exc.response.status_code}")
    except Exception as exc:  # noqa: BLE001 - 出网失败原因很多，统一按不可用降级
        return _weather_down(type(exc).__name__)

    # 单坐标返回对象、多坐标返回数组：两种都要能吃
    rows = raw if isinstance(raw, list) else [raw]
    if len(rows) != len(targets):
        return _weather_down("返回条数与请求园区数不符")

    lines: list[str] = []
    items: list[dict[str, Any]] = []
    for name, row in zip(targets, rows, strict=False):
        if not isinstance(row, dict):
            return _weather_down("返回结构异常")
        cur = row.get("current") or {}
        daily = row.get("daily") or {}
        code = cur.get("weather_code")
        desc = _WMO_TEXT.get(int(code), f"天气码 {code}") if code is not None else "未知"
        temp = cur.get("temperature_2m")
        wind = cur.get("wind_speed_10m")
        tmax = (daily.get("temperature_2m_max") or [None])[0]
        tmin = (daily.get("temperature_2m_min") or [None])[0]
        prob = (daily.get("precipitation_probability_max") or [None])[0]
        advice = _weather_advice(prob, tmax)

        lines.append(
            f"{name}：{desc}，当前 {temp}℃，今日 {tmin}~{tmax}℃，"
            f"降水概率 {prob}%，风速 {wind}km/h。{advice}"
        )
        items.append(
            {
                "campus": name,
                "campus_code": _CAMPUS_GEO[name][0],
                "desc": desc,
                "temperature": temp,
                "temp_max": tmax,
                "temp_min": tmin,
                "precip_prob": prob,
                "wind_speed": wind,
                "advice": advice,
            }
        )

    return ToolResult(
        name="weather_query",
        readonly=True,
        summary=("数据来源：外部气象 API（Open-Meteo），仅供参考。\n" + "\n".join(lines))[
            :_MAX_CHARS
        ],
        data={"source": "open-meteo", "items": items},
    )


async def _builtin_stats(args: dict[str, Any], _user: CurrentUser, db: AsyncSession) -> ToolResult:
    days = min(int(args.get("days") or 7), 90)
    since = datetime.now() - timedelta(days=days)
    alive = (BizTicket.is_deleted == 0,)

    total = (
        await db.execute(select(func.count()).select_from(BizTicket).where(*alive))
    ).scalar_one()
    recent = (
        await db.execute(
            select(func.count()).select_from(BizTicket).where(*alive, BizTicket.create_at >= since)
        )
    ).scalar_one()
    perm = (
        await db.execute(
            select(func.count()).select_from(BizTicket).where(*alive, BizTicket.is_permission == 1)
        )
    ).scalar_one()
    by_status = (
        await db.execute(
            select(BizTicket.status, func.count()).where(*alive).group_by(BizTicket.status)
        )
    ).all()
    by_group = (
        await db.execute(
            select(BizTicket.group_code, func.count()).where(*alive).group_by(BizTicket.group_code)
        )
    ).all()
    groups = {
        d.dict_key: d.dict_value for d in await DictRepository(db).list_by_type("ticket_group")
    }

    status_txt = "、".join(
        f"{STATUS_LABEL.get(s, s)} {c}" for s, c in sorted(by_status, key=lambda x: -x[1])
    )
    group_txt = "、".join(
        f"{ticket_rules.GROUP_LABEL.get(g, groups.get(g, g))} {c}"
        for g, c in sorted(by_group, key=lambda x: -x[1])
    )
    return ToolResult(
        name="builtin_stats",
        readonly=True,
        summary=(
            f"近 {days} 天新增 {recent} 张，累计 {total} 张；权限类 {perm} 张。"
            f"\n按状态：{status_txt}\n按专业组：{group_txt}"
        )[:_MAX_CHARS],
        data={
            "days": days,
            "recent": recent,
            "total": total,
            "permission": perm,
            "by_status": {STATUS_LABEL.get(s, s): c for s, c in by_status},
            "by_group": {groups.get(g, g): c for g, c in by_group},
        },
    )


_HANDLERS = {
    "rag_search": _rag_search,
    "ticket_query": _ticket_query,
    "ticket_batch_group": _ticket_batch_group,
    "weather_query": _weather_query,
    "builtin_stats": _builtin_stats,
}


def schemas_for(agent_id: str) -> list[dict[str, Any]]:
    """按智能体绑定的工具产出 tools 参数；未注册的名称（如 builtin_stats）跳过。"""
    return [TOOLS[n].schema() for n in AGENT_TOOLS.get(agent_id, ()) if n in TOOLS]


def tools_of(agent_id: str) -> list[dict[str, Any]]:
    return [TOOLS[n].to_dict() for n in AGENT_TOOLS.get(agent_id, ()) if n in TOOLS]


def ensure_tool(name: str) -> ToolSpec:
    spec = TOOLS.get(name)
    if spec is None:
        raise BizException(ErrorCode.PARAM_INVALID, f"未注册的工具：{name}", 400)
    return spec
