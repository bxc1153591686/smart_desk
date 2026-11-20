"""环境自检（doctor）：回答"这套环境现在能不能正常跑起来"。

不猜、不估算，逐项实测：配置是否齐全、MySQL 通不通、迁移是否到最新、核心表在不在、
向量索引与库表片段数是否一致、embedding / LLM 是否可达、业务数据是否齐备、图检索实际
落在哪个后端。每项给出结论 + 失败时的修复方向，最后一行给总判断与退出码。

用法（在 backend 目录下）：
    uv run python -m scripts.check_env             # 全量，含外部 API 实测
    uv run python -m scripts.check_env --offline   # 只查本地，不调外部 API（无网/省钱）
    uv run python -m scripts.check_env --json      # 机器可读，给 CI 或别的脚本用

退出码：0 全部通过（允许有警告）；1 有致命项失败，环境不可用。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

import pymysql

BACKEND_DIR = Path(__file__).resolve().parents[1]

OK = "ok"
WARN = "warn"
FAIL = "fail"
SKIP = "skip"

MARKS = {OK: "✓", WARN: "!", FAIL: "✗", SKIP: "-"}

# 迁移到最新后应当存在于库里的表；缺任何一张都说明库没初始化或迁移没跑完
REQUIRED_TABLES = {
    "sys_user",
    "sys_role",
    "sys_permission",
    "biz_ticket",
    "biz_ticket_event",
    "biz_faq_candidate",
    "rag_document",
    "rag_chunk",
    "ai_chat_session",
    "ai_chat_message",
    "ai_exec_record",
    "biz_eval_case",
}


@dataclass
class Check:
    """一项检查的结果。critical=False 的失败只警告，不阻断。"""

    title: str
    status: str
    detail: str
    hint: str = ""
    critical: bool = True


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(
        self, title: str, status: str, detail: str, hint: str = "", *, critical: bool = True
    ) -> None:
        self.checks.append(Check(title, status, detail, hint, critical))

    @property
    def blocked(self) -> bool:
        return any(c.status == FAIL and c.critical for c in self.checks)


def _width(text: str) -> int:
    """终端显示宽度：中文/全角算 2，否则对齐会歪。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


# --------------------------------------------------------------------------- 各项检查
def check_settings(report: Report) -> None:
    from app.core.config import settings, validate_required_settings

    problems = validate_required_settings()
    if problems:
        report.add("关键配置", FAIL, "；".join(problems), "按 .env.example 补齐后重跑")
        return
    report.add(
        "关键配置",
        OK,
        f"{settings.app_name} · env={settings.app_env} · "
        f"LLM={settings.llm_provider} · EMB={settings.embedding_provider}",
    )


def _db_kwargs() -> dict:
    """从 settings 的异步 URL 反推同步连接参数，避免脚本再读一遍 .env。"""
    from app.core.config import settings

    parsed = urlparse(settings.async_database_url)
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": parsed.port or 3306,
        "user": parsed.username or "root",
        "password": unquote(parsed.password or ""),
        "database": (parsed.path or "/").lstrip("/"),
        "charset": "utf8mb4",
        "connect_timeout": 5,
    }


def check_database(report: Report) -> pymysql.connections.Connection | None:
    """连库并一次性把迁移版本、表、数据规模都取出来，后面几项检查复用。"""
    try:
        conn = pymysql.connect(**_db_kwargs())
    except Exception as exc:  # noqa: BLE001 —— 连不上就是连不上，原因打印出来即可
        report.add(
            "MySQL 连接",
            FAIL,
            f"{type(exc).__name__}: {exc}",
            "确认服务已启动；核对 .env 的 DATABASE_URL 或 MYSQL_HOST/PORT/USER/PASSWORD",
        )
        return None

    with conn.cursor() as cur:
        cur.execute("SELECT VERSION()")
        version = cur.fetchone()[0]
    report.add("MySQL 连接", OK, f"MySQL {version}")

    _check_migration(report, conn)
    _check_tables(report, conn)
    return conn


def _check_migration(report: Report, conn: pymysql.connections.Connection) -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    try:
        head = ScriptDirectory.from_config(cfg).get_current_head()
    except Exception as exc:  # noqa: BLE001
        report.add("迁移版本", WARN, f"读不到迁移脚本：{exc}", "检查 backend/alembic 是否完整")
        return

    with conn.cursor() as cur:
        try:
            cur.execute("SELECT version_num FROM alembic_version")
            row = cur.fetchone()
        except pymysql.err.ProgrammingError:
            row = None

    current = row[0] if row else None
    if current is None:
        report.add(
            "迁移版本",
            FAIL,
            "库里没有 alembic_version，迁移未执行",
            "cd backend && uv run alembic upgrade head",
        )
    elif current != head:
        report.add(
            "迁移版本",
            FAIL,
            f"当前 {current[:8]}，最新 {head[:8]}",
            "cd backend && uv run alembic upgrade head",
        )
    else:
        report.add("迁移版本", OK, f"已是最新 {head[:8]}")


def _check_tables(report: Report, conn: pymysql.connections.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()"
        )
        tables = {row[0] for row in cur.fetchall()}
    missing = sorted(REQUIRED_TABLES - tables)
    if missing:
        report.add(
            "核心表",
            FAIL,
            "缺 " + "、".join(missing),
            "先跑迁移：cd backend && uv run alembic upgrade head",
        )
    else:
        report.add("核心表", OK, f"{len(tables)} 张表，核心表齐全")


def check_knowledge_data(report: Report, conn: pymysql.connections.Connection) -> int:
    """返回库里的片段数，供向量索引一致性比对。"""
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM rag_document WHERE is_deleted = 0")
        docs = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM rag_chunk")
        chunks = cur.fetchone()[0]

    if docs == 0:
        report.add(
            "知识库数据",
            WARN,
            "0 篇文档",
            "知识库管理页上传文档，或跑 demo 数据脚本",
            critical=False,
        )
    else:
        report.add("知识库数据", OK, f"{docs} 篇文档 / {chunks} 个片段")
    return chunks


def check_vector_store(report: Report, chunks: int) -> None:
    from app.rag.vector_store import get_vector_store

    try:
        health = asyncio.run(get_vector_store().health())
    except Exception as exc:  # noqa: BLE001 —— 维度不一致也在这里暴露
        report.add(
            "向量索引",
            FAIL,
            f"{type(exc).__name__}: {str(exc)[:160]}",
            "换过 embedding 模型时需换 CHROMA_COLLECTION 或清空 chroma_data 后重建索引",
        )
        return

    vectors = health["vectors"]
    detail = f"collection={health['collection']} · {vectors} 条 / {health['dim']} 维"
    if chunks and vectors != chunks:
        report.add(
            "向量索引",
            WARN,
            detail + f"，库内片段 {chunks} 条，不一致",
            "知识库页点『重建索引』，把索引与库表对齐",
            critical=False,
        )
    else:
        report.add("向量索引", OK, detail)


def check_embedding(report: Report) -> None:
    from app.rag.embedder import get_embedder

    async def probe() -> list[float]:
        out = await get_embedder().embed(["环境自检"])
        return out[0]

    started = time.perf_counter()
    try:
        vec = asyncio.run(asyncio.wait_for(probe(), timeout=20))
    except Exception as exc:  # noqa: BLE001
        report.add(
            "Embedding 接口",
            FAIL,
            f"{type(exc).__name__}: {str(exc)[:120]}",
            "检查 DASHSCOPE_API_KEY 与出网；离线联调可设 EMBEDDING_PROVIDER=stub",
        )
        return
    cost = int((time.perf_counter() - started) * 1000)
    report.add("Embedding 接口", OK, f"{len(vec)} 维 · {cost}ms")


def check_llm(report: Report) -> None:
    from app.rag.llm import get_llm

    async def probe() -> str:
        reply = await get_llm().chat(
            [{"role": "user", "content": "只回复两个字符：ok"}], max_tokens=8
        )
        return (reply.content or "").strip()

    started = time.perf_counter()
    try:
        answer = asyncio.run(asyncio.wait_for(probe(), timeout=30))
    except Exception as exc:  # noqa: BLE001
        report.add(
            "LLM 接口",
            FAIL,
            f"{type(exc).__name__}: {str(exc)[:120]}",
            "检查 key 与额度；也可把 LLM_PROVIDER 切到 openai/ollama",
        )
        return
    cost = int((time.perf_counter() - started) * 1000)
    report.add("LLM 接口", OK, f"回复 {answer[:12]!r} · {cost}ms")


def check_graph(report: Report) -> None:
    from app.core.config import settings
    from app.rag.graph import get_graph_store

    if not settings.rag_graph_enabled:
        report.add("图检索", SKIP, "RAG_GRAPH_ENABLED=false，已关闭")
        return
    store = get_graph_store()
    detail = f"后端 {store.backend}"
    if settings.neo4j_uri and store.backend != "neo4j":
        report.add(
            "图检索",
            WARN,
            detail + "（配置了 NEO4J_URI 但连不上，已降级内存图）",
            "确认 Neo4j 已启动、驱动已安装；不需要图库时把 NEO4J_URI 留空即可",
            critical=False,
        )
    else:
        report.add("图检索", OK, detail)


def check_business_data(report: Report, conn: pymysql.connections.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT status, COUNT(*) FROM biz_ticket GROUP BY status")
        by_status = dict(cur.fetchall())
        cur.execute("SELECT COUNT(*) FROM biz_faq_candidate WHERE status = 'pending'")
        pending_faq = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM biz_eval_case")
        cases = cur.fetchone()[0]

    total = sum(by_status.values())
    detail = (
        f"工单 {total}（{_status_brief(by_status)}）· 待复核 FAQ {pending_faq} · 评估用例 {cases}"
    )
    if total == 0:
        report.add(
            "业务数据",
            WARN,
            detail,
            "本地联调可跑 uv run python -m scripts.seed_dev_data 初始化",
            critical=False,
        )
    else:
        report.add("业务数据", OK, detail)


def _status_brief(by_status: dict[str, int]) -> str:
    if not by_status:
        return "空"
    return " / ".join(f"{k} {v}" for k, v in sorted(by_status.items(), key=lambda kv: -kv[1]))


# --------------------------------------------------------------------------- 输出
def print_report(report: Report) -> None:
    title_w = max(_width(c.title) for c in report.checks) + 2
    for c in report.checks:
        line = f"[{MARKS[c.status]}] {_pad(c.title, title_w)}{c.detail}"
        print(line.rstrip())
        if c.hint and c.status in (WARN, FAIL):
            print(f"    {' ' * title_w}→ {c.hint}")

    counts = {s: sum(1 for c in report.checks if c.status == s) for s in (OK, WARN, FAIL, SKIP)}
    print()
    print(
        f"共 {len(report.checks)} 项：通过 {counts[OK]} · 警告 {counts[WARN]} · "
        f"失败 {counts[FAIL]} · 跳过 {counts[SKIP]}"
    )
    if report.blocked:
        bad = [c.title for c in report.checks if c.status == FAIL and c.critical]
        print(f"结论：环境不可用，需先处理 {'、'.join(bad)}")
    elif counts[WARN]:
        print("结论：核心链路可用，警告项按提示处理即可")
    else:
        print("结论：环境就绪")


def main() -> int:
    parser = argparse.ArgumentParser(description="运行环境自检")
    parser.add_argument("--offline", action="store_true", help="跳过 embedding / LLM 外部调用")
    parser.add_argument("--json", action="store_true", help="输出 JSON 而不是表格")
    args = parser.parse_args()

    report = Report()
    check_settings(report)
    conn = check_database(report)
    if conn is not None:
        chunks = check_knowledge_data(report, conn)
        check_business_data(report, conn)
        conn.close()
    else:
        chunks = 0

    if conn is not None:
        check_vector_store(report, chunks)
    check_graph(report)
    if args.offline:
        report.add("Embedding 接口", SKIP, "已按 --offline 跳过")
        report.add("LLM 接口", SKIP, "已按 --offline 跳过")
    else:
        check_embedding(report)
        check_llm(report)

    if args.json:
        print(
            json.dumps(
                {"blocked": report.blocked, "checks": [asdict(c) for c in report.checks]},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print_report(report)
    return 1 if report.blocked else 0


if __name__ == "__main__":
    sys.exit(main())
