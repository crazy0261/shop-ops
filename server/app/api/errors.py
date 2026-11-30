"""统一错误：`{code, message, hint, trace_id}`，未知异常不泄露堆栈与敏感值。"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.trace import TRACE_HEADER, current_trace_id

logger = logging.getLogger("shopops.errors")

DEFAULT_CODES = {
    400: "request.invalid",
    401: "auth.required",
    403: "permission.denied",
    404: "not_found",
    409: "state.conflict",
    422: "request.invalid",
    429: "rate.limited",
    500: "internal.error",
    503: "dependency.unavailable",
}


class AppError(Exception):
    """业务可预期的错误；由全局处理器转成统一错误体。"""

    def __init__(self, status_code: int, code: str, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.hint = hint


def error_body(code: str, message: str, hint: str) -> dict[str, str]:
    return {
        "code": code,
        "message": message,
        "hint": hint,
        "trace_id": current_trace_id(),
    }


def _error_response(status_code: int, code: str, message: str, hint: str = "") -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=error_body(code, message, hint),
        headers={TRACE_HEADER: current_trace_id()},
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error_response(exc.status_code, exc.code, exc.message, exc.hint)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # 只报字段位置与错误类型，不回显提交值，避免口令等敏感输入进入响应。
        fields = []
        for error in exc.errors():
            loc = ".".join(str(part) for part in error.get("loc", ()) if part != "body")
            fields.append(loc or "body")
        hint = "; ".join(sorted(set(fields)))
        return _error_response(422, "request.invalid", "请求参数不合法", hint)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = DEFAULT_CODES.get(exc.status_code, "request.failed")
        message = exc.detail if isinstance(exc.detail, str) else "请求失败"
        return _error_response(exc.status_code, code, message)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        # 只记异常类型与追踪标识，不记异常文本，防止密钥或口令进日志。
        logger.error("internal.error trace_id=%s type=%s", current_trace_id(), type(exc).__name__)
        return _error_response(500, "internal.error", "服务器内部错误", "把 trace_id 发给管理员定位")
