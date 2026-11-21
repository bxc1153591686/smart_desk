"""业务异常与全局异常处理器（api_spec.md：200/400/401/403/404/500）。

错误码分段（前端拦截器按段做提示与跳转）：
  1xxx 认证与用户   2xxx 工单   3xxx FAQ   4xxx 知识库/检索/会话
  5xxx 评估         6xxx 智能体/模型     9xxx 系统
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("smartdesk.error")


class ErrorCode:
    # 1xxx 认证与用户
    UNAUTHORIZED = 1001
    TOKEN_EXPIRED = 1002
    FORBIDDEN = 1003
    USER_NOT_FOUND = 1004
    USER_EXISTS = 1005
    BAD_CREDENTIALS = 1006
    # 2xxx 工单
    TICKET_NOT_FOUND = 2001
    TICKET_STATUS_ILLEGAL = 2002
    TICKET_NO_DUP = 2003
    TICKET_PERMISSION_FORCE_SECOND_LINE = 2004
    # 3xxx FAQ
    FAQ_NOT_FOUND = 3001
    FAQ_NOT_CONFIRMED = 3002
    FAQ_SELF_REVIEW = 3003
    FAQ_STATUS_ILLEGAL = 3004
    # 4xxx 知识库
    DOC_NOT_FOUND = 4001
    KB_UNSUPPORTED_FILE = 4002
    KB_PARSE_FAILED = 4003
    KB_EMBEDDING_FAILED = 4004
    KB_NOT_READY = 4005
    CHAT_SESSION_NOT_FOUND = 4006
    # 5xxx 评估
    EVAL_CASE_NOT_FOUND = 5001
    EVAL_NO_CASES = 5002
    EVAL_RUN_FAILED = 5003
    # 6xxx 智能体
    AGENT_TOOL_LIMIT = 6001
    AGENT_WRITE_NEED_CONFIRM = 6002
    MODEL_CALL_FAILED = 6003
    AGENT_NOT_FOUND = 6004
    AGENT_DISABLED = 6005
    # 7xxx 运营周报
    REPORT_NOT_FOUND = 7001
    # 9xxx 系统
    PARAM_INVALID = 9001
    INTERNAL_ERROR = 9999


class BizException(Exception):
    """业务异常：Service 层抛出，由 handler 统一转 {code,msg,data:None}。"""

    def __init__(
        self,
        code: int,
        msg: str,
        http_status: int = 400,
        data: Any = None,
    ) -> None:
        self.code = code
        self.msg = msg
        self.http_status = http_status
        self.data = data
        super().__init__(msg)


def _body(code: int, msg: str, data: Any = None) -> dict[str, Any]:
    return {"code": code, "msg": msg, "data": data}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(BizException)
    async def _biz_handler(_: Request, exc: BizException) -> JSONResponse:
        # 业务异常是预期内的分支，用 warning 而不是 error，避免污染错误告警
        logger.warning("biz_error code=%s msg=%s", exc.code, exc.msg)
        return JSONResponse(
            status_code=exc.http_status,
            content=_body(exc.code, exc.msg, exc.data),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        # 只回第一条错误的字段与原因：前端弹窗要能直接读懂，堆栈不外泄
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first.get("loc", []) if x != "body")
        msg = f"参数校验失败：{loc} {first.get('msg', '')}".strip()
        return JSONResponse(status_code=400, content=_body(ErrorCode.PARAM_INVALID, msg))

    @app.exception_handler(StarletteHTTPException)
    async def _http_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # FastAPI 默认 404/405 返回 {"detail": ...}，与 {code,msg,data} 契约冲突；
        # 这里统一改写成契约结构，前端拦截器才能一致处理（否则 404 会走错分支）。
        code_map = {401: ErrorCode.UNAUTHORIZED, 403: ErrorCode.FORBIDDEN}
        code = code_map.get(exc.status_code, 9000 + exc.status_code)
        return JSONResponse(
            status_code=exc.status_code,
            content=_body(code, str(exc.detail)),
        )

    @app.exception_handler(IntegrityError)
    async def _integrity_handler(_: Request, exc: IntegrityError) -> JSONResponse:
        # 唯一键冲突转友好提示；其余完整性错误不暴露表名与 SQL
        raw = str(getattr(exc, "orig", exc))
        if "Duplicate entry" in raw or "1062" in raw:
            return JSONResponse(
                status_code=400,
                content=_body(ErrorCode.TICKET_NO_DUP, "数据已存在，请勿重复提交"),
            )
        logger.error("integrity_error raw=%s", raw)
        return JSONResponse(
            status_code=400,
            content=_body(ErrorCode.INTERNAL_ERROR, "数据完整性校验失败"),
        )

    @app.exception_handler(Exception)
    async def _fallback_handler(request: Request, exc: Exception) -> JSONResponse:
        # 兜底 500：堆栈只进日志，客户端只拿到"内部错误"
        logger.exception("unhandled error path=%s", request.url.path)
        return JSONResponse(
            status_code=500,
            content=_body(ErrorCode.INTERNAL_ERROR, "服务器内部错误，请联系管理员"),
        )
