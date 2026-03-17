"""
core_server.middleware
~~~~~~~~~~~~~~~~~~~~~~

请求级日志中间件：
- 为每个请求分配 request_id（或复用上游 X-Request-ID）
- 记录 method/path/status/耗时/ip
- 将 request_id 回写到响应头，便于前后端联调定位
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Callable

from django.http import HttpRequest, HttpResponse

logger: logging.Logger = logging.getLogger("request")


class RequestLogMiddleware:
    """记录 API 请求关键指标的中间件。"""

    def __init__(self, get_response: Callable) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.request_id = request_id  # type: ignore[attr-defined]
        start = time.perf_counter()

        response = self.get_response(request)

        duration_ms = (time.perf_counter() - start) * 1000
        response["X-Request-ID"] = request_id

        # 仅记录 API 请求，减少噪音
        if request.path.startswith("/api/"):
            logger.info(
                "request completed | id=%s method=%s path=%s status=%s duration_ms=%.1f ip=%s",
                request_id,
                request.method,
                request.path,
                response.status_code,
                duration_ms,
                request.META.get("REMOTE_ADDR", "-"),
            )

        return response
