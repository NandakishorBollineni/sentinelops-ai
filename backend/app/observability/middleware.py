"""Request context middleware: correlation ids and access logging.

Accepts an inbound `X-Request-ID` (useful when a gateway or the SRE team already
has one) but validates it first: a header is untrusted input and goes into every
log line, so anything that is not a short opaque token is replaced.
"""

from __future__ import annotations

import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.context import clear_request_id, set_request_id

logger = logging.getLogger("sentinelops.access")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_MAX_LOGGED_PATH = 200


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        inbound = request.headers.get("x-request-id", "")
        request_id = inbound if _REQUEST_ID_RE.match(inbound) else uuid.uuid4().hex
        set_request_id(request_id)
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # The exception handlers log the detail; this records the failure and
            # re-raises so the response is still an error, never a 200.
            logger.exception(
                "request_crashed",
                extra={"method": request.method, "path": request.url.path[:_MAX_LOGGED_PATH]},
            )
            raise
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            clear_request_id()

        response.headers["X-Request-ID"] = request_id
        logger.info(
            "request_completed",
            extra={
                "method": request.method,
                "path": request.url.path[:_MAX_LOGGED_PATH],
                "status": response.status_code,
                "duration_ms": duration_ms,
                "request_id": request_id,
            },
        )
        return response
