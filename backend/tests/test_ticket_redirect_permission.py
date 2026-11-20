"""二线错分退回弹窗的可用性回归约束。

二线点「错分退回」时，弹窗打开会先调 /tickets/assignees 加载「建议处理人」下拉。
该端点若只挂 ticket:assign（一线权限），二线会被 403 拦在弹窗这一步，
连「确认退回」都走不到——而退回接口本身用 ticket:redirect 是正确的。
锁定：名单查询端点必须对 ticket:review（二线）放行。
"""

from typing import get_args, get_type_hints

from app.api.v1.tickets import list_assignees, redirect_ticket


def _permission_codes(func) -> set[str]:
    """从端点的 Annotated[..., Depends(require_any_permission('a','b'))] 里取出所有权限码。"""
    codes: set[str] = set()
    for hint in get_type_hints(func, include_extras=True).values():
        for meta in get_args(hint):
            dep = getattr(meta, "dependency", None)
            if dep is not None and dep.__closure__:
                for cell in dep.__closure__:
                    value = cell.cell_contents
                    if isinstance(value, (str, tuple)):
                        items = value if isinstance(value, tuple) else (value,)
                        codes.update(
                            i for i in items if isinstance(i, str) and i.startswith("ticket:")
                        )
    return codes


def test_assignees_endpoint_allows_secondline() -> None:
    codes = _permission_codes(list_assignees)
    assert "ticket:review" in codes, (
        f"名单查询端点必须对二线(ticket:review)放行，否则错分退回弹窗打不开，实际 {codes}"
    )


def test_redirect_endpoint_allows_secondline() -> None:
    codes = _permission_codes(redirect_ticket)
    assert "ticket:redirect" in codes, (
        f"错分退回端点必须对二线(ticket:redirect)放行，实际 {codes}"
    )
