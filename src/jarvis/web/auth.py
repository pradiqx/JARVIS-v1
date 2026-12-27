"""Loopback token authentication, SameSite cookie validation, and Origin guard."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from urllib.parse import urlparse

from starlette.requests import Request
from starlette.responses import Response
from starlette.websockets import WebSocket

COOKIE_NAME = "jarvis_panel_session"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _extract_hostname(host_or_url: str, *, is_url: bool = False) -> str:
    raw = host_or_url.strip()
    if not raw:
        return ""
    if is_url:
        parsed = urlparse(raw)
        return (parsed.hostname or "").strip().lower()
    # Host header may be host:port or [::1]:8765
    if raw.startswith("[") and "]" in raw:
        return raw[1 : raw.index("]")].lower()
    if ":" in raw:
        return raw.split(":", 1)[0].strip().lower()
    return raw.lower()


def is_loopback_host(host_header: str) -> bool:
    """Return True if HTTP Host header strictly points to loopback."""
    host = _extract_hostname(host_header, is_url=False)
    return host in _LOOPBACK_HOSTS


def is_allowed_origin(origin_header: str | None) -> bool:
    """Validate HTTP/WebSocket Origin header to reject cross-site attacks."""
    if not origin_header or not origin_header.strip():
        return True
    parsed = urlparse(origin_header.strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    return (parsed.hostname or "").strip().lower() in _LOOPBACK_HOSTS


class WebAuthManager:
    """Generates per-launch session credentials and authenticates REST/WebSocket requests."""

    def __init__(self, *, launch_token: str | None = None) -> None:
        self._launch_token = launch_token or secrets.token_urlsafe(24)
        self._cookie_secret = secrets.token_bytes(32)
        self._session_cookie_value = self._sign_value(self._launch_token)

    @property
    def launch_token(self) -> str:
        """One-time/bootstrap token appended to initial localhost launch URL."""
        return self._launch_token

    def _sign_value(self, raw: str) -> str:
        digest = hmac.new(self._cookie_secret, raw.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"v1.{digest}"

    def _token_matches(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        return hmac.compare_digest(candidate.strip(), self._launch_token)

    def _cookie_matches(self, candidate: str | None) -> bool:
        if not candidate:
            return False
        return hmac.compare_digest(candidate.strip(), self._session_cookie_value)

    def set_session_cookie(self, response: Response) -> None:
        """Set HttpOnly SameSite=Strict session cookie after token bootstrap."""
        response.set_cookie(
            key=COOKIE_NAME,
            value=self._session_cookie_value,
            httponly=True,
            samesite="strict",
            path="/",
        )

    def check_http_origin_and_host(self, request: Request) -> tuple[bool, str]:
        """Verify Host and Origin headers stay strictly within loopback."""
        host = request.headers.get("host", "")
        if host and not is_loopback_host(host):
            return (False, "Blocked non-loopback Host header.")
        origin = request.headers.get("origin")
        if not is_allowed_origin(origin):
            return (False, "Blocked cross-origin request.")
        return (True, "")

    def is_http_authenticated(self, request: Request) -> bool:
        """Authenticate via session cookie, Authorization Bearer header, or ?token=."""
        cookie_val = request.cookies.get(COOKIE_NAME)
        if self._cookie_matches(cookie_val):
            return True
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer ") and self._token_matches(auth_header[7:]):
            return True
        query_token = request.query_params.get("token")
        return self._token_matches(query_token)

    def has_valid_bootstrap_token(self, request: Request) -> bool:
        """Return True specifically when request carries matching ?token= query parameter."""
        return self._token_matches(request.query_params.get("token"))

    def is_ws_authenticated(self, websocket: WebSocket) -> bool:
        """Authenticate WebSocket upgrade via loopback Origin + cookie or ?token=."""
        origin = websocket.headers.get("origin")
        if not is_allowed_origin(origin):
            return False
        cookie_val = websocket.cookies.get(COOKIE_NAME)
        if self._cookie_matches(cookie_val):
            return True
        query_token = websocket.query_params.get("token")
        if self._token_matches(query_token):
            return True
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            return self._token_matches(auth_header[7:])
        return False


__all__ = [
    "COOKIE_NAME",
    "WebAuthManager",
    "is_allowed_origin",
    "is_loopback_host",
]
