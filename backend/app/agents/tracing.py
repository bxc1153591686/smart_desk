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

## 为什么必须显式传 client（踩过的坑）

只设 `LANGSMITH_*` 环境变量是不够的：本项目 `.env` 由 pydantic-settings 解析进 `settings`
对象，**不会写回 `os.environ`**；而 LangSmith SDK 只认环境变量，读不到就退回默认的
`api.smith.langchain.com`。于是 APAC 的 key 被打到美国端点，返回 401——更糟的是这个错误
发生在后台批量线程里，只打一行日志，业务侧仍拿到 run_id，页面上就出现一个点进去 404 的
trace 链接。所以这里显式构造 `Client(api_url=..., api_key=...)` 交给 RunTree，区域由配置
唯一决定，不依赖 SDK 的默认值。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

_KIND_BY_PREFIX = {"agent": "agent", "llm": "llm", "tool": "tool", "skill": "skill"}

_client_lock = threading.Lock()
_client: Any = None


def get_client() -> Any:
    """进程内共享的 LangSmith 客户端。

    一个 Client 自带后台批量线程与会话池，每次运行新建会不断堆线程；而 LangSmith 的
    上报是异步批量的（auto_batch_tracing 默认开），所以这里单例复用即可。
    """
    global _client
    if _client is not None:
        return _client
    with _client_lock:
        if _client is None:
            from langsmith import Client

            _client = Client(
                api_url=settings.langsmith_endpoint,
                api_key=settings.langsmith_api_key,
            )
            logger.info(
                "langsmith 上报已启用：endpoint=%s project=%s",
                settings.langsmith_endpoint,
                settings.langsmith_project,
            )
    return _client


def flush(timeout: float = 10.0) -> bool:
    """把后台缓冲区里的 run 立刻刷出去，返回是否成功。

    正常请求不调用：批量线程会自己发。CLI 自检与进程退出时才需要，否则进程一结束，
    缓冲区里最后几秒的 span 直接丢掉。
    """
    if not settings.langsmith_tracing or not settings.langsmith_api_key:
        return False
    try:
        get_client().flush(timeout=timeout)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("langsmith flush 失败：%s", exc)
        return False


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
    # 当前打开的 span 栈：嵌套 span（skill:kb_qa 里再开 tool:rag_search）必须在 LangSmith
    # 里表现为父子关系，否则整棵 trace 被压平，看不出谁调了谁
    _stack: list[Any] = field(default_factory=list, repr=False)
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
                client=get_client(),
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
        if child is not None:
            self._stack.append(child)
        try:
            yield node
        except Exception as exc:
            node.status = "error"
            node.detail = f"{type(exc).__name__}: {str(exc)[:120]}"
            self._pop(child)
            self._end_child(child, error=str(exc)[:200])
            raise
        finally:
            node.cost_ms = int((time.perf_counter() - started) * 1000)
            self.spans.append(node)
            if node.status == "ok":
                self._pop(child)
                self._end_child(child, outputs={"ms": node.cost_ms, "detail": node.detail})

    def _start_child(self, name: str, kind: str, inputs: dict[str, Any] | None) -> Any:
        if not self.online or self._root is None:
            return None
        # 挂到"当前打开的 span"下：嵌套调用才长成树，否则全挂在根上是平的
        parent = self._stack[-1] if self._stack else self._root
        try:
            child = parent.create_child(
                name=name, run_type="tool" if kind == "tool" else "chain", inputs=inputs or {}
            )
            # 立刻建（pending）：一是 LangSmith 里能看到"正在跑哪一步"，二是子节点先于
            # 父节点落库时不会被当成孤儿——嵌套 span 的子先结束，这是常态
            child.post()
            return child
        except Exception:  # noqa: BLE001
            return None

    def _pop(self, child: Any) -> None:
        if child is not None and self._stack and self._stack[-1] is child:
            self._stack.pop()

    def _end_child(
        self, child: Any, *, outputs: dict | None = None, error: str | None = None
    ) -> None:
        """结束一个 span：同样用 update_run，理由见 finish() 的注释。"""
        if child is None:
            return
        try:
            child.end(outputs=outputs, error=error)
            get_client().update_run(
                child.id,
                end_time=datetime.now(UTC),
                outputs=outputs,
                error=error,
            )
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
        """收尾根节点。

        **不能只再 `post()` 一次**：`post()` 走的是 `create_run`，同一个 run id 创建两次时
        服务端并不保证把 `end_time` 补上——实测约一半的 trace 永远停在 `pending`，子 span
        全绿、根节点灰着，看着像"运行没结束"。`update_run` 是"把已存在的 run 结束掉"的
        官方入口，连发 3 条全 success，所以这里显式用它。
        """
        if not self.online or self._root is None:
            return
        payload = outputs or {"spans": len(self.spans)}
        try:
            self._root.end(outputs=payload, error=error)
            get_client().update_run(
                self._root.id,
                end_time=datetime.now(UTC),
                outputs=payload,
                error=error,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("langsmith 收尾失败：%s", exc)

    def skeleton(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self.spans]


def project_url() -> str | None:
    """项目页地址：优先用显式配置，否则用 org-id + project-id 拼。

    为什么不在 .env 里直接写死整条 URL：那段地址里两段 uuid 换账号就变，写死等于把
    环境耦合进代码；拆成 org/project 两个 id 后，`.env.example` 能说清"这两个值去哪抄"。
    """
    explicit = (settings.langsmith_project_url or "").rstrip("/")
    if explicit:
        return explicit
    org = settings.langsmith_org_id.strip()
    project = settings.langsmith_project_id.strip()
    if not org or not project:
        return None
    base = (settings.langsmith_web_url or "").rstrip("/")
    if not base:
        return None
    return f"{base}/o/{org}/projects/p/{project}"


def trace_url(run_id: str | None) -> str | None:
    """trace 跳转链接：拼不出项目地址就不给链接。

    LangSmith 的 run 深链是 `/o/<org>/projects/p/<project>/r/<run_id>`，三段 id 缺一段
    都点不开；硬拼一个看起来能点的地址，点进去 404 比没有按钮更糟。所以只显示 run id。
    """
    base = project_url()
    if not run_id or not base:
        return None
    return f"{base}/r/{run_id}"


def new_local_id() -> str:
    """离线时给前端一个稳定的"本次运行"标识（不入库，仅同一次响应内使用）。"""
    return f"local-{uuid.uuid4().hex[:12]}"
