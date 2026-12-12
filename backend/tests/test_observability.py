"""Logging: JSON shape, redaction, correlation id."""

from __future__ import annotations

import io
import json
import logging

from app.core.context import clear_request_id, set_request_id
from app.observability.logging import configure_logging, redact


def _capture(level: str = "INFO") -> tuple[io.StringIO, logging.Logger]:
    stream = io.StringIO()
    configure_logging(level=level, service="test-svc", environment="test", stream=stream, force=True)
    return stream, logging.getLogger("sentinelops.test")


def test_log_lines_are_json_with_service_and_request_id():
    stream, logger = _capture()
    set_request_id("req-123")
    try:
        logger.info("incident_created", extra={"incident_id": "abc"})
    finally:
        clear_request_id()
    payload = json.loads(stream.getvalue().strip().splitlines()[-1])
    assert payload["level"] == "INFO"
    assert payload["service"] == "test-svc"
    assert payload["message"] == "incident_created"
    assert payload["request_id"] == "req-123"
    assert payload["incident_id"] == "abc"


def test_sensitive_keys_are_redacted_from_extra_and_message():
    stream, logger = _capture()
    logger.info("login attempt", extra={"password": "hunter2", "email": "a@example.com"})
    logger.info("token exchange access_token=eyJhbGciOi.payload.sig for user")
    lines = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
    assert lines[0]["password"] == "[redacted]"
    assert lines[0]["email"] == "a@example.com"
    assert "eyJhbGciOi" not in lines[1]["message"]
    assert "[redacted]" in lines[1]["message"]


def test_redact_handles_nested_structures():
    result = redact({"outer": {"api_key": "abc", "list": [{"secret": "x"}]}})
    assert result["outer"]["api_key"] == "[redacted]"
    assert result["outer"]["list"][0]["secret"] == "[redacted]"
