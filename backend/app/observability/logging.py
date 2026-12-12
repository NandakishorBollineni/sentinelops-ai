"""Structured JSON logging with request correlation and redaction.

One line per event, machine-parseable, and every record carries the request id
so an API call, its SQL and its audit row can be tied together. Redaction runs
in the formatter, not at each call site, so a secret cannot leak by being passed
in `extra` somewhere new.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any, Iterable

from app.core.context import get_request_id

REDACTED = "[redacted]"

# Keys whose values never reach a log line, matched case-insensitively on the
# attribute name or on a `key=value` token inside the message.
SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "hashed_password",
        "new_password",
        "current_password",
        "token",
        "access_token",
        "refresh_token",
        "authorization",
        "api_key",
        "apikey",
        "secret",
        "jwt_secret",
        "cookie",
        "set-cookie",
        "session_id",
        "aws_secret_access_key",
        "aws_session_token",
        "credit_card",
    }
)

_TOKEN_PATTERN = re.compile(
    r"(?i)\b(" + "|".join(sorted(SENSITIVE_KEYS, key=len, reverse=True)) + r")\b(\s*[=:]\s*)([^\s,;&'\"]+)"
)

_RESERVED = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def redact(value: Any) -> Any:
    """Recursively replace sensitive values."""
    if isinstance(value, dict):
        return {
            key: (REDACTED if str(key).lower() in SENSITIVE_KEYS else redact(item))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _TOKEN_PATTERN.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", value)
    return value


class JsonFormatter(logging.Formatter):
    def __init__(self, *, service: str, environment: str) -> None:
        super().__init__()
        self.service = service
        self.environment = environment

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service,
            "environment": self.environment,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        request_id = get_request_id()
        if request_id:
            payload["request_id"] = request_id

        for key, value in record.__dict__.items():
            if key in _RESERVED or key.startswith("_"):
                continue
            payload[key] = REDACTED if key.lower() in SENSITIVE_KEYS else redact(value)

        if record.exc_info:
            payload["exception"] = {
                "type": record.exc_info[0].__name__ if record.exc_info[0] else None,
                "message": redact(str(record.exc_info[1])) if record.exc_info[1] else None,
                "stack": redact(self.formatException(record.exc_info)),
            }
        return json.dumps(payload, default=str, separators=(",", ":"))


def configure_logging(
    *,
    level: str = "INFO",
    service: str = "sentinelops-api",
    environment: str = "local",
    stream: Any = None,
    force: bool = False,
    extra_handlers: Iterable[logging.Handler] = (),
) -> None:
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter(service=service, environment=environment))

    root = logging.getLogger()
    if force:
        for existing in list(root.handlers):
            root.removeHandler(existing)
    root.handlers = [handler, *extra_handlers]
    root.setLevel(level.upper())

    # uvicorn installs its own handlers; route them through the JSON formatter.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
