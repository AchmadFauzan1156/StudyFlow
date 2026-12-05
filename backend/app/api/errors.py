"""Format error seragam: {code, message, request_id, details}."""

import logging
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("studyflow.api")
access_logger = logging.getLogger("studyflow.access")

REQUEST_ID_HEADER = "X-Request-ID"

_STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "invalid_input",
    429: "quota_exceeded",
    503: "service_unavailable",
}


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: Any = None,
                 headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.headers = headers
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def request_id_of(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


def _error_response(request: Request, status_code: int, code: str, message: str, details: Any = None,
                    headers: dict[str, str] | None = None):
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "request_id": request_id_of(request),
            "details": details,
        },
        headers={**(headers or {}), REQUEST_ID_HEADER: request_id_of(request)},
    )


def _log_access(request: Request, status: int, started: float) -> None:
    """Satu baris per permintaan. Path memakai template rute (tanpa ID) dan tanpa query string."""
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    if path.startswith("/health") or path == "/metrics":
        return  # healthcheck dan scrape berkala hanya akan membanjiri log
    user_id = getattr(request.state, "user_id", None)
    access_logger.info(
        "%s %s %s", request.method, path, status,
        extra={
            "request_id": request_id_of(request),
            "method": request.method,
            "path": path,
            "status": status,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            "user_id": str(user_id) if user_id else None,
        },
    )


def install_error_handling(app: FastAPI) -> None:
    @app.middleware("http")
    async def assign_request_id(request: Request, call_next):
        # Selalu buat ID sendiri; jangan memantulkan header dari klien ke log/response.
        request.state.request_id = uuid.uuid4().hex
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[REQUEST_ID_HEADER] = request.state.request_id
            return response
        finally:
            _log_access(request, status, started)

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError):
        return _error_response(request, exc.status_code, exc.code, exc.message, exc.details, exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException):
        code = _STATUS_CODES.get(exc.status_code, "http_error")
        message = exc.detail if isinstance(exc.detail, str) else code
        return _error_response(request, exc.status_code, code, message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError):
        details = [
            {"loc": list(err.get("loc", [])), "msg": err.get("msg"), "type": err.get("type")}
            for err in exc.errors()
        ]
        return _error_response(request, 422, "invalid_input", "Input tidak valid", details)

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        logger.exception("Unhandled error (request_id=%s)", request_id_of(request))
        return _error_response(request, 500, "internal_error", "Terjadi kesalahan pada server")
