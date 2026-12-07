import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, *, details=None, headers=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def unauthorized():
    return AppError(401, "UNAUTHORIZED", "登录凭据无效")


def not_found():
    return AppError(404, "NOT_FOUND", "资源不存在")


def error_response(request, status, code, message, headers=None, details=None):
    request_id = request.state.request_id
    error = {"code": code, "message": message, "request_id": request_id}
    if details is not None:
        error["details"] = details
    return JSONResponse(
        {"error": error},
        status_code=status,
        headers={**(headers or {}), "X-Request-Id": request_id},
    )


def install_error_handlers(app: FastAPI):
    @app.middleware("http")
    async def trace_request(request: Request, call_next):
        request.state.request_id = "req_" + uuid4().hex
        response = await call_next(request)
        # Starlette answers rejected CORS preflights directly, outside exception handlers.
        if (
            request.method == "OPTIONS"
            and "access-control-request-method" in request.headers
            and "origin" in request.headers
            and response.status_code == 400
        ):
            headers = {
                k: v
                for k, v in response.headers.items()
                if k not in {"content-length", "content-type"}
            }
            return error_response(
                request, 400, "VALIDATION_ERROR", "跨域预检请求无效", headers
            )
        response.headers["X-Request-Id"] = request.state.request_id
        return response

    @app.exception_handler(AppError)
    async def application_error(request, exc):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else exc.headers
        return error_response(
            request, exc.status, exc.code, exc.message, headers, exc.details
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Return field locations only: validation inputs may contain secrets.
        fields = ", ".join(".".join(map(str, item["loc"])) for item in exc.errors())
        return error_response(
            request, 400, "VALIDATION_ERROR", f"请求参数无效 ({fields})"
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        codes = {
            400: "VALIDATION_ERROR",
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
            422: "VALIDATION_ERROR",
        }
        return error_response(
            request,
            exc.status_code,
            codes.get(exc.status_code, "HTTP_ERROR"),
            str(exc.detail),
            exc.headers,
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        logger.error(
            "Unhandled error in request %s (%s)",
            request.state.request_id,
            type(exc).__name__,
        )
        return error_response(request, 500, "INTERNAL_ERROR", "服务端内部错误")
