"""知识库种子导入：把 data/seed/kb 下的演示语料灌进库。

## 为什么要有这个命令

阶段一的演示语料只有 4 篇（20 个片段），在**任何**检索方式下都是 100% 命中——语料太小，
候选池比 top_k 还小，混合检索、重排无从体现差异。要证明检索链路真的有效，必须把语料扩到
几十篇、并加入与 IT 主题相邻的干扰文档。手工在页面上点几十次上传既慢又不可复现，
所以把"导入演示语料"固化成一条命令：

    uv run python -m app.cli.seed_kb              # 增量导入（同名已存在则跳过）
    uv run python -m app.cli.seed_kb --replace    # 同名文档先删后重建（改了文档内容时用）
    uv run python -m app.cli.seed_kb --only 邮箱 --replace   # 只重建匹配到的篇目
    uv run python -m app.cli.seed_kb --dry-run    # 只列出将要做什么

## 为什么复用 KbService 而不是直接写表

种子数据必须和页面上传走完全相同的路径（解析 → 分块 → 向量化 → 落库 → 失效 BM25 指纹），
否则"命令导入的结果"和"用户点上传的结果"会不一致，评估结论就没法互相对照。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select

from app.core.config import REPO_ROOT, settings
from app.core.deps import CurrentUser, SessionLocal
from app.models.rag import RagDocument
from app.models.user import SysUser
from app.repositories.role_repo import RoleRepository
from app.services.kb_service import KbService

DEFAULT_DIR = REPO_ROOT / "data" / "seed" / "kb"


async def _load_owner(db, username: str) -> CurrentUser:
    """种子文档的"上传人"：取一个真实账号，否则文档列表里 owner 为空会显示未归属。

    权限按角色实时读库（与登录时的口径一致），而不是硬编码 admin 直通——
    这样即便有人拿 operator 账号跑导入，也不会绕过权限校验。
    """
    user = (
        await db.execute(
            select(SysUser).where(SysUser.username == username, SysUser.is_deleted == 0)
        )
    ).scalar_one_or_none()
    if user is None:
        raise SystemExit(f"账号 {username} 不存在，请先执行 deploy/sql 初始化脚本")
    roles = RoleRepository(db)
    role = await roles.get_by_id(user.role_id)
    if role is None:
        raise SystemExit(f"账号 {username} 的角色 {user.role_id} 不存在")
    perms = await roles.permission_codes(user.role_id)
    return CurrentUser(
        id=user.id,
        username=user.username,
        name=user.name,
        role_code=role.code,
        perms=frozenset(perms),
    )


async def _existing_ids(db, names: list[str]) -> dict[str, int]:
    rows = await db.execute(
        select(RagDocument.id, RagDocument.doc_name).where(
            RagDocument.doc_name.in_(names), RagDocument.is_deleted == 0
        )
    )
    return {name: doc_id for doc_id, name in rows.all()}


def _collect_files(root: Path) -> list[Path]:
    """扫描语料目录。

    放在同步函数里（而不是 await 之间直接 rglob）：CLI 是一次性进程，这里没有并发压力，
    但它避免了在 async 栈里做阻塞 IO 的写法被复制到真正的请求路径上。
    """
    if not root.exists():
        raise SystemExit(f"目录不存在：{root}")
    files = sorted(p for p in root.rglob("*") if p.suffix.lower() in {".md", ".txt", ".pdf"})
    if not files:
        raise SystemExit(f"{root} 下没有可导入的文件")
    return files


async def seed(
    files: list[Path], *, owner: str, replace: bool, dry_run: bool
) -> tuple[int, int, int]:
    """返回 (新增, 重建, 跳过) 篇数。"""
    async with SessionLocal() as db:
        user = await _load_owner(db, owner)
        kb = KbService(db)
        existing = await _existing_ids(db, [f.name for f in files])
        added = replaced = skipped = 0
        for path in files:
            name = path.name
            if name in existing:
                if not replace:
                    print(f"  跳过（已存在）  {name}")
                    skipped += 1
                    continue
                if dry_run:
                    print(f"  将重建        {name}")
                    replaced += 1
                    continue
                await kb.delete(existing[name], user, ip="cli:seed")
                print(f"  已删除旧版本    {name}")
                replaced += 1
            if dry_run:
                print(f"  将导入        {name}")
                added += 1
                continue
            raw = path.read_bytes()
            out = await kb.upload(
                filename=name,
                raw=raw,
                remark="演示语料（app.cli.seed_kb 导入）",
                user=user,
                ip="cli:seed",
            )
            print(f"  ✓ {name:44s} {out.chunk_count:3d} 片段  {len(raw) / 1024:5.1f} KB")
            added += 1
        return added, replaced, skipped


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导入 data/seed/kb 下的演示语料")
    parser.add_argument("--dir", default=str(DEFAULT_DIR), help="语料目录（递归扫描 md/txt/pdf）")
    parser.add_argument("--owner", default="admin", help="登记为上传人的账号")
    parser.add_argument("--replace", action="store_true", help="同名文档先删除再重建")
    parser.add_argument("--only", default="", help="只处理文件名包含这些关键字的文档（逗号分隔）")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不改库")
    args = parser.parse_args(argv)

    files = _collect_files(Path(args.dir))
    keys = [k.strip() for k in args.only.split(",") if k.strip()]
    if keys:
        files = [f for f in files if any(k in f.name for k in keys)]
        if not files:
            raise SystemExit(f"--only {args.only} 没有匹配到文件")

    print(f"语料目录：{Path(args.dir)}")
    print(
        f"待处理文件：{len(files)} 篇，分块 size={settings.chunk_size} "
        f"overlap={settings.chunk_overlap}，向量模型={settings.embedding_model}"
    )
    added, replaced, skipped = await seed(
        files, owner=args.owner, replace=args.replace, dry_run=args.dry_run
    )
    print(f"本次结果：新增 {added} 篇、重建 {replaced} 篇、跳过 {skipped} 篇")
    if not args.dry_run:
        # 打印最终口径：评估结论必须能对上"多少篇 / 多少片段"
        async with SessionLocal() as db:
            rows = (
                (
                    await db.execute(
                        select(RagDocument.chunk_count).where(
                            RagDocument.is_deleted == 0, RagDocument.status == "ready"
                        )
                    )
                )
                .scalars()
                .all()
            )
        print(f"库内合计：{len(rows)} 篇、{sum(rows)} 个片段")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
