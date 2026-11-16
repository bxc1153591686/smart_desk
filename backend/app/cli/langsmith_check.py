"""LangSmith 接通自检：一命令验证"能上报、能查到、链接能拼"。

## 为什么需要这个命令

LangSmith 的上报是后台批量线程做的，认证失败不会抛到业务代码里，只在日志里留一行
401——业务侧照样拿到 run_id，运行台上就出现一个点进去 404 的链接。靠"跑一次问问看"
排查这种静默失败很费时间。这个命令把全链路拆成四步，每步都给出可执行的结论：

1. 配置是否齐（缺哪项直接点名）
2. 能否写入（真发一条最小 trace）
3. 能否回读（查项目、查 run，确认没被打到别的区域）
4. 链接能否拼（org-id + project-id，拼不出就打印去哪抄）

用法：

    uv run python -m app.cli.langsmith_check           # 自检（会真发一条 trace）
    uv run python -m app.cli.langsmith_check --dry-run # 只看配置，不发请求
"""

from __future__ import annotations

import argparse
import sys
import time

import httpx

from app.agents.tracing import AgentTrace, flush, project_url, trace_url
from app.core.config import settings

_MASK = 8


def _mask(key: str) -> str:
    if not key:
        return "（空）"
    if len(key) <= _MASK * 2:
        return "*" * len(key)
    return f"{key[:_MASK]}…{key[-4:]}（{len(key)} 位）"


def _print_config() -> list[str]:
    """打印配置，返回缺失项清单。"""
    print("== 1. 配置 ==")
    print(f"  LANGSMITH_TRACING     {settings.langsmith_tracing}")
    print(f"  LANGSMITH_ENDPOINT    {settings.langsmith_endpoint}")
    print(f"  LANGSMITH_API_KEY     {_mask(settings.langsmith_api_key)}")
    print(f"  LANGSMITH_PROJECT     {settings.langsmith_project}")
    print(f"  LANGSMITH_WEB_URL     {settings.langsmith_web_url}")
    print(f"  LANGSMITH_ORG_ID      {settings.langsmith_org_id or '（空）'}")
    print(f"  LANGSMITH_PROJECT_ID  {settings.langsmith_project_id or '（空）'}")

    missing: list[str] = []
    if not settings.langsmith_tracing:
        missing.append("LANGSMITH_TRACING=true")
    if not settings.langsmith_api_key:
        missing.append("LANGSMITH_API_KEY")
    if not settings.langsmith_endpoint:
        missing.append("LANGSMITH_ENDPOINT")
    return missing


def _headers() -> dict[str, str]:
    return {"x-api-key": settings.langsmith_api_key}


def _find_project(client: httpx.Client) -> dict | None:
    """按项目名查项目，顺手拿到 project-id（run 深链要用）。"""
    resp = client.get(
        f"{settings.langsmith_endpoint}/api/v1/sessions",
        params={"name": settings.langsmith_project},
        headers=_headers(),
    )
    resp.raise_for_status()
    for item in resp.json():
        if item.get("name") == settings.langsmith_project:
            return item
    return None


def _find_run(client: httpx.Client, session_id: str, run_id: str) -> dict | None:
    """查 run。摄取是异步的，刚发完可能查不到，所以给几次重试。

    先找 id 完全相等的根节点：trace 里的子 span 也带同一个 trace_id，按 trace_id 匹配
    会先撞上子节点，回读出 `tool:check` 而不是 `agent:...`，容易误判成"根节点丢了"。
    """
    for attempt in range(6):
        resp = client.post(
            f"{settings.langsmith_endpoint}/api/v1/runs/query",
            headers=_headers(),
            json={
                "session": [session_id],
                "limit": 20,
                "select": ["id", "name", "run_type", "status", "trace_id", "start_time"],
            },
        )
        if resp.status_code == 200:
            runs = resp.json().get("runs", [])
            for run in runs:
                if run.get("id") == run_id:
                    return run
            for run in runs:
                if run.get("trace_id") == run_id:
                    return run
        time.sleep(1.0 + attempt)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="langsmith_check", description="LangSmith 接通自检")
    parser.add_argument("--dry-run", action="store_true", help="只检查配置，不发任何请求")
    args = parser.parse_args(argv)

    missing = _print_config()
    if missing:
        print("\n[未通过] 缺少配置：" + "、".join(missing))
        print("  在 .env 里补齐后重试；模板见 .env.example 的 LangSmith 段。")
        return 1
    if args.dry_run:
        print("\n[dry-run] 配置齐全，未发请求。")
        return 0

    # ---- 2. 写入 ----------------------------------------------------------
    print("\n== 2. 写入一条最小 trace ==")
    trace = AgentTrace(agent_id="langsmith-check", question="接通自检")
    if not trace.online or not trace.run_id:
        print("[未通过] AgentTrace 未能初始化在线 trace，检查 SDK 是否安装：")
        print("  cd backend && uv add langsmith")
        return 1
    with trace.span("llm:check", kind="llm", detail="自检步骤"):
        time.sleep(0.01)
    with trace.span("tool:check", kind="tool", detail="自检工具"):
        time.sleep(0.01)
    trace.finish(outputs={"check": "ok"})
    run_id = trace.run_id
    print(f"  已提交 run_id={run_id}（后台批量线程发送）")

    if not flush():
        print("[未通过] 缓冲区 flush 失败，见上方日志。")
        return 1
    print("  flush 完成")

    # ---- 3. 回读 ----------------------------------------------------------
    print("\n== 3. 回读校验 ==")
    with httpx.Client(timeout=20.0) as client:
        try:
            project = _find_project(client)
        except httpx.HTTPStatusError as exc:
            print(f"[未通过] 查询项目失败：HTTP {exc.response.status_code}")
            if exc.response.status_code == 401:
                print("  401 说明 key 与端点不匹配——APAC 的 key 不能打到美国端点。")
                print(f"  当前端点：{settings.langsmith_endpoint}")
            return 1
        if project is None:
            print(f"[未通过] 端点上没有名为 {settings.langsmith_project} 的项目。")
            print("  上报可能打到了别的区域，或后台线程还没把第一条写进去。")
            return 1
        project_id = project["id"]
        print(f"  项目 {settings.langsmith_project} 存在，project_id={project_id}")

        run = _find_run(client, project_id, run_id)
        if run is None:
            print(f"[未通过] 项目里查不到 run {run_id}。")
            print("  常见原因：key 属于另一个 org、或 flush 后摄取延迟。")
            return 1
        print(f"  run 已入库：name={run.get('name')} status={run.get('status')}")

    # ---- 4. 链接 ----------------------------------------------------------
    print("\n== 4. 跳转链接 ==")
    base = project_url()
    if base is None:
        print("  拼不出项目地址：LANGSMITH_ORG_ID / LANGSMITH_PROJECT_ID 没配全。")
        print(f"  直接填这两项即可（project_id 已查到：{project_id}）：")
        print(f"    LANGSMITH_ORG_ID={settings.langsmith_org_id or '<org-id>'}")
        print(f"    LANGSMITH_PROJECT_ID={project_id}")
        print("  org-id 在控制台地址栏 /o/ 后面那一段。")
        return 2

    link = trace_url(run_id)
    print(f"  项目页：{base}")
    print(f"  本次 run：{link}")
    print("\n[通过] 上报、回读、链接三段都通。")
    if settings.langsmith_project_id != project_id:
        print(f"  提示：建议把 LANGSMITH_PROJECT_ID 固定为 {project_id}，否则别人配环境要重查。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
