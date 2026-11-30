"""追踪标识：沿用请求带的 `X-Trace-Id`，没有就生成一个。"""

from __future__ import annotations

import uuid
from contextvars import ContextVar

from starlette.requests import Request
from starlette.responses import Response

TRACE_HEADER = "X-Trace-Id"

_current: ContextVar[str | None] = ContextVar("trace_id", default=None)


def current_trace_id() -> str:
    return _current.get() or "-"


def set_trace_id(value: str) -> object:
    return _current.set(value)


def reset_trace_id(token: object) -> None:
    _current.reset(token)


def pick_trace_id(request: Request) -> str:
    incoming = (request.headers.get(TRACE_HEADER) or "").strip()
    if incoming and len(incoming) <= 128:
        return incoming
    return uuid.uuid4().hex


async def trace_middleware(request: Request, call_next) -> Response:
    trace_id = pick_trace_id(request)
    token = set_trace_id(trace_id)
    try:
        response = await call_next(request)
    finally:
        reset_trace_id(token)
    response.headers[TRACE_HEADER] = trace_id
    return response
