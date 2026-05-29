"""Request-ID, structured-log, and Prometheus middlewares."""

from __future__ import annotations

import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from structlog.contextvars import bind_contextvars, clear_contextvars

from ..logging_setup import get_logger
from ..metrics import http_request_duration_seconds, http_requests_total

_log = get_logger("fx.api")


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        bind_contextvars(request_id=rid, path=request.url.path)
        started = time.monotonic()
        try:
            resp = await call_next(request)
        finally:
            duration = time.monotonic() - started
            route = request.scope.get("route")
            route_path = getattr(route, "path", request.url.path)
            http_requests_total.labels(
                method=request.method,
                route=route_path,
                status=str(getattr(resp, "status_code", 500)) if "resp" in locals() else "500",
            ).inc()
            http_request_duration_seconds.labels(
                method=request.method, route=route_path
            ).observe(duration)
            _log.info(
                "http.request",
                method=request.method,
                path=request.url.path,
                duration_ms=round(duration * 1000, 1),
            )
            clear_contextvars()
        resp.headers["x-request-id"] = rid
        return resp
