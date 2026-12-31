"""Shared error classification, Retry-After parsing, and user-friendly formatting helpers."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from pydantic import ValidationError

ErrorKind = Literal[
    "transient_network",
    "rate_limited",
    "auth",
    "permission",
    "service_disabled",
    "not_found",
    "validation",
    "timeout",
    "policy_blocked",
    "unknown",
]

RETRY_BACKOFF_SECONDS: tuple[float, ...] = (0.5, 1.5)
RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
MAX_RETRY_AFTER_SECONDS = 10.0


@dataclass(frozen=True)
class ClassifiedError:
    """Normalized error category, message, retryability, and recovery guidance."""

    kind: ErrorKind
    message: str
    retryable: bool
    recovery_hint: str
    status_code: int | None = None
    retry_after_seconds: float | None = None

    def format_with_hint(self) -> str:
        """Render a concise single-line message with actionable recovery hint."""
        if self.recovery_hint and self.recovery_hint.lower() not in self.message.lower():
            return f"{self.message} Hint: {self.recovery_hint}"
        return self.message


def parse_retry_after(header_value: str | None) -> float | None:
    """Parse numeric Retry-After header seconds, capped to avoid long blocking stalls."""
    if not header_value:
        return None
    raw = header_value.strip()
    if not raw:
        return None
    try:
        secs = float(raw)
    except ValueError:
        return None
    if not math.isfinite(secs) or secs < 0:
        return None
    return min(secs, MAX_RETRY_AFTER_SECONDS)


def format_validation_error(tool_name: str, exc: ValidationError) -> str:
    """Format Pydantic ValidationError into concise field names and reasons."""
    parts: list[str] = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(p) for p in err.get("loc") or ()) or "input"
        msg = str(err.get("msg") or "invalid value")
        parts.append(f"{loc} ({msg})")
    detail = "; ".join(parts) if parts else str(exc)
    return f"Invalid arguments for '{tool_name}': {detail}."


def _extract_reason_tokens(payload: Any) -> list[str]:
    tokens: list[str] = []
    if not isinstance(payload, dict):
        return tokens
    if isinstance(payload.get("error"), str):
        tokens.append(payload["error"])
    err_obj = payload.get("error")
    if isinstance(err_obj, dict):
        status = err_obj.get("status")
        if isinstance(status, str):
            tokens.append(status)
        tokens.extend(
            item["reason"]
            for item in err_obj.get("errors") or []
            if isinstance(item, dict) and isinstance(item.get("reason"), str)
        )
        tokens.extend(
            detail["reason"]
            for detail in err_obj.get("details") or []
            if isinstance(detail, dict) and isinstance(detail.get("reason"), str)
        )
    return tokens


def classify_error(
    exc_or_msg: BaseException | str,
    *,
    status_code: int | None = None,
    retry_after_header: str | None = None,
    service: str | None = None,
    error_payload: Any = None,
) -> ClassifiedError:
    """Classify an exception, HTTP status, or message into a normalized ClassifiedError."""
    svc = service.strip() if service and service.strip() else "Service"
    raw_msg = str(exc_or_msg).strip() or (
        type(exc_or_msg).__name__ if isinstance(exc_or_msg, BaseException) else "Unknown error"
    )
    low = raw_msg.lower()
    reasons = [r.lower() for r in _extract_reason_tokens(error_payload)]
    retry_after = parse_retry_after(retry_after_header)

    if status_code is None and isinstance(exc_or_msg, httpx.HTTPStatusError):
        status_code = exc_or_msg.response.status_code
        if retry_after is None:
            retry_after = parse_retry_after(exc_or_msg.response.headers.get("Retry-After"))

    if isinstance(exc_or_msg, ValidationError):
        return ClassifiedError(
            kind="validation",
            message=raw_msg,
            retryable=False,
            recovery_hint="Check the required fields and value types, then try again.",
            status_code=status_code,
        )

    if isinstance(exc_or_msg, (TimeoutError, httpx.TimeoutException)) or "timed out" in low:
        return ClassifiedError(
            kind="timeout",
            message=raw_msg,
            retryable=True,
            recovery_hint=f"{svc} took too long to respond. Retry shortly.",
            status_code=status_code,
            retry_after_seconds=retry_after,
        )

    if isinstance(exc_or_msg, (httpx.ConnectError, httpx.NetworkError, httpx.RemoteProtocolError)):
        return ClassifiedError(
            kind="transient_network",
            message=raw_msg,
            retryable=True,
            recovery_hint=f"Network connection to {svc} failed. Check internet and retry.",
            status_code=status_code,
            retry_after_seconds=retry_after,
        )

    if any(
        tok in reasons or tok in low
        for tok in ("service_disabled", "accessnotconfigured", "has not been used in project")
    ):
        return ClassifiedError(
            kind="service_disabled",
            message=raw_msg,
            retryable=False,
            recovery_hint=f"Enable the {svc} API in Google Cloud Console and retry.",
            status_code=status_code,
        )

    if (
        any(
            tok in reasons or tok in low
            for tok in (
                "invalid_grant",
                "unauthenticated",
                "oauth not connected",
                "token refresh",
                "missing google_refresh_token",
                "invalid_client",
            )
        )
        or status_code == 401
        or (
            isinstance(exc_or_msg, PermissionError)
            and ("oauth" in low or "token" in low or "reconnect" in low or "auth" in low)
        )
    ):
        return ClassifiedError(
            kind="auth",
            message=raw_msg,
            retryable=False,
            recovery_hint="Reconnect Google Workspace in Plugins -> Workspace and try again.",
            status_code=status_code,
        )

    if any(
        tok in reasons or tok in low
        for tok in (
            "insufficientpermissions",
            "access_token_scope_insufficient",
            "insufficient authentication scopes",
            "access_denied",
        )
    ) or status_code == 403:
        return ClassifiedError(
            kind="permission",
            message=raw_msg,
            retryable=False,
            recovery_hint="Check account permissions or reconnect with the required OAuth scopes.",
            status_code=status_code,
        )

    if isinstance(exc_or_msg, PermissionError) or "blocked" in low or "denied by policy" in low:
        return ClassifiedError(
            kind="policy_blocked",
            message=raw_msg,
            retryable=False,
            recovery_hint="Review Action Tiers or security rules if you want to allow this action.",
            status_code=status_code,
        )

    if (
        status_code == 429
        or any(tok in reasons for tok in ("ratelimitexceeded", "userratelimitexceeded"))
        or "rate limit" in low
    ):
        return ClassifiedError(
            kind="rate_limited",
            message=raw_msg,
            retryable=True,
            recovery_hint=f"{svc} rate limit reached. Wait a moment and retry.",
            status_code=status_code or 429,
            retry_after_seconds=retry_after,
        )

    if status_code == 404 or "notfound" in reasons or "not found" in low:
        return ClassifiedError(
            kind="not_found",
            message=raw_msg,
            retryable=False,
            recovery_hint="Verify the target ID, path, or resource still exists.",
            status_code=status_code,
        )

    if status_code in {408, 500, 502, 503, 504} or any(
        tok in low
        for tok in (
            "http 500",
            "http 502",
            "http 503",
            "http 504",
            "temporarily unavailable",
            "connection reset",
        )
    ):
        return ClassifiedError(
            kind="transient_network",
            message=raw_msg,
            retryable=True,
            recovery_hint=f"{svc} returned a temporary server error. Retry shortly.",
            status_code=status_code,
            retry_after_seconds=retry_after,
        )

    if "invalid arguments" in low or "validationerror" in low:
        return ClassifiedError(
            kind="validation",
            message=raw_msg,
            retryable=False,
            recovery_hint="Check the provided arguments and try again.",
            status_code=status_code,
        )

    return ClassifiedError(
        kind="unknown",
        message=raw_msg,
        retryable=False,
        recovery_hint="",
        status_code=status_code,
    )


__all__ = [
    "MAX_RETRY_AFTER_SECONDS",
    "RETRYABLE_HTTP_STATUSES",
    "RETRY_BACKOFF_SECONDS",
    "ClassifiedError",
    "ErrorKind",
    "classify_error",
    "format_validation_error",
    "parse_retry_after",
]
