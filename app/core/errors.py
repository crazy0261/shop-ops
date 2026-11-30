"""统一错误：所有对外失败都长 {code, message, hint} 三件套。

契约第四节：
失败：{"ok":false,"error":{"code":"E_XXX","message":"人话","hint":"怎么办"}}
"""

from __future__ import annotations


class AppError(Exception):
    code = "E_INTERNAL"
    http_status = 400

    def __init__(
        self,
        message: str = "内部错误",
        hint: str = "把这条错误连同时间点发给维护的人",
        code: str | None = None,
        http_status: int | None = None,
        extra: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        if code:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        self.extra = extra or {}

    def payload(self) -> dict:
        err = {"code": self.code, "message": self.message, "hint": self.hint}
        if self.extra:
            err["detail"] = self.extra
        return {"ok": False, "error": err}


class BadRequest(AppError):
    code = "E_BAD_REQUEST"
    http_status = 400


class NotFound(AppError):
    code = "E_NOT_FOUND"
    http_status = 404


class DBError(AppError):
    code = "E_DB"
    http_status = 500


class LLMError(AppError):
    code = "E_LLM_UPSTREAM"
    http_status = 502


class LLMQuotaError(LLMError):
    code = "E_LLM_QUOTA"
    http_status = 402


class LLMRateError(LLMError):
    code = "E_LLM_RATE"
    http_status = 429


class LLMConfigError(LLMError):
    code = "E_LLM_CONFIG"
    http_status = 500


class LLMAuthError(LLMError):
    code = "E_LLM_AUTH"
    http_status = 401


class LLMRequestError(LLMError):
    code = "E_LLM_REQUEST"
    http_status = 400


class LLMTimeoutError(LLMError):
    code = "E_LLM_TIMEOUT"
    http_status = 504


class LLMUnsupportedError(LLMError):
    code = "E_LLM_UNSUPPORTED"
    http_status = 501


class TaskError(AppError):
    code = "E_TASK"
    http_status = 400


def error_response(code: str, message: str, hint: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, "hint": hint}}
