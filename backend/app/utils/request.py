"""请求上下文小工具。"""

from fastapi import Request


def client_ip(request: Request) -> str | None:
    """取客户端 IP 写审计。

    不读 X-Forwarded-For：阶段一没有反向代理，取它等于让调用方自己决定日志里的 IP。
    真上 Nginx 后在这里加"仅信任内网代理"的判断，而不是现在无脑透传。
    """
    return request.client.host if request.client else None
