"""Unit tests for shared error classification, Retry-After parsing, and validation formatting."""

from __future__ import annotations

import httpx
import pytest
from pydantic import BaseModel, Field, ValidationError

from jarvis.core.errors import classify_error, format_validation_error, parse_retry_after


class _SampleArgs(BaseModel):
    count: int = Field(ge=1, le=5)
    name: str = Field(min_length=1)


def test_parse_retry_after_handles_valid_invalid_and_cap() -> None:
    assert parse_retry_after(None) is None
    assert parse_retry_after("") is None
    assert parse_retry_after("not-a-number") is None
    assert parse_retry_after("-3") is None
    assert parse_retry_after("2.5") == 2.5
    assert parse_retry_after("120") == 10.0


def test_format_validation_error_is_concise() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _SampleArgs(count=99, name="")
    msg = format_validation_error("demo_tool", exc_info.value)
    assert "demo_tool" in msg
    assert "count" in msg
    assert "name" in msg
    assert "[{" not in msg


def test_classify_error_google_and_network_categories() -> None:
    c_disabled = classify_error(
        "Calendar API returned HTTP 403",
        status_code=403,
        service="Google Calendar",
        error_payload={"error": {"details": [{"reason": "SERVICE_DISABLED"}]}},
    )
    assert c_disabled.kind == "service_disabled"
    assert c_disabled.retryable is False
    assert "Enable the Google Calendar API" in c_disabled.recovery_hint

    c_scope = classify_error(
        "Insufficient authentication scopes",
        status_code=403,
        service="Gmail",
        error_payload={"error": {"errors": [{"reason": "insufficientPermissions"}]}},
    )
    assert c_scope.kind == "permission"
    assert c_scope.retryable is False

    c_auth = classify_error("invalid_grant: Token expired", status_code=401, service="Google OAuth")
    assert c_auth.kind == "auth"
    assert "Reconnect" in c_auth.recovery_hint

    c_429 = classify_error(
        "Too Many Requests", status_code=429, retry_after_header="3", service="Gmail"
    )
    assert c_429.kind == "rate_limited"
    assert c_429.retryable is True
    assert c_429.retry_after_seconds == 3.0

    c_503 = classify_error("HTTP 503", status_code=503, service="Google Drive")
    assert c_503.kind == "transient_network"
    assert c_503.retryable is True

    c_net = classify_error(httpx.ConnectError("offline"), service="Gmail")
    assert c_net.kind == "transient_network"
    assert c_net.retryable is True

    c_timeout = classify_error(TimeoutError("deadline"), service="my_tool")
    assert c_timeout.kind == "timeout"
    assert c_timeout.retryable is True

    c_404 = classify_error("Not found", status_code=404, service="Google Drive")
    assert c_404.kind == "not_found"
    assert c_404.retryable is False
