"""Unified application error definitions and HTTP exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import redact_obj, redact_text


class AppError(Exception):
    """Domain error mapped deterministically to the REST error contract."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        retryable: bool = False,
        field_errors: dict[str, str] | None = None,
        event_ref: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.field_errors = field_errors or {}
        self.event_ref = event_ref


def register_exception_handlers(app: FastAPI) -> None:
    """Attach safe, sanitized JSON error handlers to the FastAPI app."""

    def _secrets(request: Request) -> list[str]:
        runtime = getattr(request.app.state, "runtime_secrets", None)
        return list(runtime) if runtime else []

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        secrets_list = _secrets(request)
        body: dict[str, Any] = {
            "code": exc.code,
            "message": redact_text(exc.message, secrets_list),
            "request_id": request_id,
            "retryable": exc.retryable,
            "field_errors": redact_obj(exc.field_errors, secrets_list),
        }
        if exc.event_ref:
            body["event_ref"] = exc.event_ref
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        secrets_list = _secrets(request)
        field_errors: dict[str, str] = {}
        for err in exc.errors():
            loc = ".".join(str(part) for part in err.get("loc", []) if part != "body")
            field_errors[loc or "body"] = redact_text(str(err.get("msg", "Invalid value")), secrets_list)
        return JSONResponse(
            status_code=422,
            content={
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed.",
                "request_id": request_id,
                "retryable": False,
                "field_errors": field_errors,
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        secrets_list = _secrets(request)
        code_map = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "CONFLICT",
            413: "PAYLOAD_TOO_LARGE",
            429: "BUDGET_EXHAUSTED",
            503: "DATABASE_BUSY",
            504: "MODEL_TIMEOUT",
        }
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": code_map.get(exc.status_code, "VALIDATION_ERROR"),
                "message": redact_text(str(exc.detail), secrets_list),
                "request_id": request_id,
                "retryable": exc.status_code in {429, 503, 504},
                "field_errors": {},
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unknown")
        # Never expose stack traces or raw exception messages that might leak secrets.
        return JSONResponse(
            status_code=500,
            content={
                "code": "INTERNAL_ERROR",
                "message": "An unexpected internal error occurred. Inspect safe audit records.",
                "request_id": request_id,
                "retryable": False,
                "field_errors": {},
            },
        )
