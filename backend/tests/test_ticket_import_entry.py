"""建单入口归并到报修验收台的回归约束。

1. 导入三端点用 ticket:submit（报修员/管理员可用，一线不可用），
   不再用 ticket:assign——否则一线分派台仍能导入，与"建单归报修台"矛盾；
2. 导入模板不含「报单人账号」列——导入的单一律归登录人本人，
   留着这列会让人误以为能指定归属（填了却不生效）。
"""

import asyncio
from typing import get_args, get_type_hints

from app.api.v1.tickets import (
    check_ticket_import,
    download_import_template,
    import_tickets,
)


def _permission_of(func) -> str | None:
    """从端点的 Annotated[..., Depends(require_permission('...'))] 里取出权限码。"""
    for hint in get_type_hints(func, include_extras=True).values():
        for meta in get_args(hint):
            dep = getattr(meta, "dependency", None)
            if dep is not None and dep.__closure__:
                for cell in dep.__closure__:
                    value = cell.cell_contents
                    if isinstance(value, str) and value.startswith("ticket:"):
                        return value
    return None


def test_import_endpoints_require_submit_permission() -> None:
    for func in (download_import_template, check_ticket_import, import_tickets):
        assert _permission_of(func) == "ticket:submit", (
            f"{func.__name__} 的权限应是 ticket:submit，实际 {_permission_of(func)}"
        )


def test_template_has_no_reporter_or_group_column() -> None:
    resp = asyncio.run(download_import_template(_=object()))  # type: ignore[arg-type]
    csv_text = resp.body.decode("utf-8-sig")
    header = csv_text.splitlines()[0]
    # 归属与专业组都不在模板里：报单人固定是登录人，专业组由一线分派时定
    assert "报单人账号" not in header
    assert "专业组" not in header
    assert header.startswith("标题,描述,园区")
