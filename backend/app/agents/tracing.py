"""智能体追踪：LangSmith APAC 上报 + 本地 span 骨架。

## 为什么本地还留一份骨架

agent_spec 要求"决策步骤只在 LangSmith，本地不另建步骤表"。但没有 trace 时（离线、
未配 key），运行台就只剩"工具 2 次、耗时 3.4s"这种数字，连调了哪两个工具都说不出，
排障等于没有。折中口径：本地只存 span 的**名称 / 类型 / 耗时 / 状态 / 一句受控说明**，
不存 prompt、不存入参出参、不存模型原文——"为什么这么决策"仍然只有 LangSmith 能回答。

## span 命名（照 agent_spec，不另起一套）

`agent:<id>` 根 → `llm:<用途>` / `tool:<name>` / `skill:<name>`，LangGraph 的节点名即步骤名。
命名是给 trace 读的：`tool:ticket_query` 一眼看出是工具，`ticket_query` 则要靠猜。

## 未配置时的行为

`LANGSMITH_TRACING=false` 或 key 为空 → `online=False`，`run_id=None`，落库后运行台显示
"未接入 trace"。不生成假 run id：一个查不到的 id 比没有 id 更浪费时间。
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_KIND_BY_PREFIX = {"agent": "agent", "llm": "llm", "tool": "tool", "skill": "skill"}


@dataclass(slots=True)
class Span:
    name: str
    kind: str
    cost_ms: int = 0
    status: str = "ok"
    detail: str | None = None
    start_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "cost_ms": self.cost_ms,
            "status": self.status,
            "detail": self.detail,
            "start_ms": self.start_ms,
        }


@dataclass(slots=True)
class AgentTrace:
    """一次智能体运行的 span 收集器。同一实例产出落库骨架与 LangSmith 上报。"""

    agent_id: str
    question: str
    spans: list[Span] = field(default_factory=list)
    run_id: str | None = None
    online: bool = False
    _root: Any = None
    # 相对起点：span 结束顺序与开始顺序不同（父 span 最后结束），前端按 start_ms 排才是时间线
    _t0: float = field(default_factory=time.perf_counter, repr=False)

    def __post_init__(self) -> None:
        self.online = bool(
            settings.langsmith_tracing
            and settings.langsmith_api_key
            and settings.langsmith_endpoint
        )
        self.run_id = self._start_root()

    # ---------------------------------------------------------------- 根节点
    def _start_root(self) -> str | None:
        if not self.online:
            return None
        try:
            from langsmith.run_trees import RunTree  # 懒导入：未装 SDK 不影响主链路

            self._root = RunTree(
                name=f"agent:{self.agent_id}",
                run_type="chain",
                inputs={"question": self.question},
                project_name=settings.langsmith_project,
            )
            self._root.post()
            return str(self._root.id)
        except Exception as exc:  # noqa: BLE001 - 追踪失败绝不能让业务失败
            logger.warning("langsmith 初始化失败，降级为本地骨架：%s", exc)
            self.online = False
            return None

    # ---------------------------------------------------------------- 子 span
    @contextmanager
    def span(
        self,
        name: str,
        kind: str | None = None,
        *,
        detail: str | None = None,
        inputs: dict[str, Any] | None = None,
    ) -> Iterator[Span]:
        """计时一个步骤。异常照常向上抛，只把状态标成 error。"""
        resolved = kind or _KIND_BY_PREFIX.get(name.split(":", 1)[0], "step")
        node = Span(name=name, kind=resolved, detail=detail)
        started = time.perf_counter()
        node.start_ms = int((started - self._t0) * 1000)
        child = self._start_child(name, resolved, inputs)
        try:
            yield node
        except Exception as exc:
            node.status = "error"
            node.detail = f"{type(exc).__name__}: {str(exc)[:120]}"
            self._end_child(child, error=str(exc)[:200])
            raise
        finally:
            node.cost_ms = int((time.perf_counter() - started) * 1000)
            self.spans.append(node)
            if node.status == "ok":
                self._end_child(child, outputs={"ms": node.cost_ms, "detail": node.detail})

    def _start_child(self, name: str, kind: str, inputs: dict[str, Any] | None) -> Any:
        if not self.online or self._root is None:
            return None
        try:
            return self._root.create_child(
                name=name, run_type="tool" if kind == "tool" else "chain", inputs=inputs or {}
            )
        except Exception:  # noqa: BLE001
            return None

    def _end_child(
        self, child: Any, *, outputs: dict | None = None, error: str | None = None
    ) -> None:
        if child is None:
            return
        try:
            child.end(outputs=outputs, error=error)
            child.post()
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- 收尾
    def add(self, name: str, kind: str, *, cost_ms: int = 0, detail: str | None = None) -> None:
        """给不便于包 contextmanager 的步骤（如路由器分类）补一条 span。"""
        self.spans.append(
            Span(
                name=name,
                kind=kind,
                cost_ms=cost_ms,
                detail=detail,
                start_ms=int((time.perf_counter() - self._t0) * 1000),
            )
        )

    @property
    def tool_calls(self) -> int:
        return sum(1 for s in self.spans if s.kind == "tool")

    def finish(self, outputs: dict[str, Any] | None = None, error: str | None = None) -> None:
        if not self.online or self._root is None:
            return
        try:
            self._root.end(outputs=outputs or {"spans": len(self.spans)}, error=error)
            self._root.post()
        except Exception as exc:  # noqa: BLE001
            logger.warning("langsmith 上报失败：%s", exc)

    def skeleton(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self.spans]


def trace_url(run_id: str | None) -> str | None:
    """trace 跳转链接：只有配了项目 URL 才能拼准，拼不准就不给链接。

    LangSmith 的 run 地址带 org 与 project 的 id，不同账号不一样；硬拼一个看起来像
    能点开的链接，点进去 404 比没有按钮更糟。所以项目 URL 走配置，没配就只显示 run id。
    """
    base = (settings.langsmith_project_url or "").rstrip("/")
    if not run_id or not base:
        return None
    return f"{base}/r/{run_id}"


def new_local_id() -> str:
    """离线时给前端一个稳定的"本次运行"标识（不入库，仅同一次响应内使用）。"""
    return f"local-{uuid.uuid4().hex[:12]}"
