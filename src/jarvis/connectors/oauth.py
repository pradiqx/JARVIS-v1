"""Google Workspace PKCE Loopback OAuth2 manager backed by Windows DPAPI secret storage."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import secrets
import time
import webbrowser
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import structlog

from jarvis.core.errors import (
    RETRY_BACKOFF_SECONDS,
    RETRYABLE_HTTP_STATUSES,
    classify_error,
    parse_retry_after,
)
from jarvis.mcp_client.config import load_env_lookup
from jarvis.security.dpapi_secrets import DPAPISecretStore

logger = structlog.get_logger(__name__)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105

DEFAULT_GOOGLE_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/contacts.readonly",
    "https://www.googleapis.com/auth/tasks",
)


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 S256 (code_verifier, code_challenge) pair."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class GoogleOAuthManager:
    """Handles PKCE loopback OAuth2 sign-in and silent token refresh via DPAPISecretStore."""

    def __init__(
        self,
        *,
        secret_store: DPAPISecretStore,
        env_file: Path | None = None,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._store = secret_store
        self._env_file = env_file
        self._http_client_factory = http_client_factory or (lambda: httpx.AsyncClient(timeout=20.0))

    def _lookup(self) -> dict[str, str]:
        return load_env_lookup(self._env_file, dpapi_path=self._store.path)

    def _get_val(self, key: str) -> str | None:
        val = self._store.get_secret(key)
        if val:
            return val
        return self._lookup().get(key) or None

    def is_connected(self) -> bool:
        """Return True when a refresh token or non-empty access token is stored."""
        return bool(self._get_val("GOOGLE_REFRESH_TOKEN") or self._get_val("GOOGLE_ACCESS_TOKEN"))

    def has_client_id(self) -> bool:
        return bool(self._get_val("GOOGLE_OAUTH_CLIENT_ID"))

    def get_gmail_address(self) -> str | None:
        addr = self._get_val("GMAIL_ADDRESS")
        return addr.strip() if addr and addr.strip() else None

    def get_app_password(self) -> str | None:
        raw = self._get_val("GMAIL_APP_PASSWORD")
        if not raw:
            return None
        cleaned = "".join(raw.split())
        return cleaned or None

    def has_app_password(self) -> bool:
        """Return True when both GMAIL_ADDRESS and GMAIL_APP_PASSWORD are stored."""
        return bool(self.get_gmail_address() and self.get_app_password())

    def get_auth_status(self) -> dict[str, Any]:
        """Return safe connectivity flags without exposing tokens or secrets."""
        oauth_ok = self.is_connected()
        app_pw_ok = self.has_app_password()
        active_mode = "oauth" if oauth_ok else ("app_password" if app_pw_ok else "disconnected")
        return {
            "oauth_connected": oauth_ok,
            "has_client_id": self.has_client_id(),
            "has_refresh_token": bool(self._get_val("GOOGLE_REFRESH_TOKEN")),
            "app_password_configured": app_pw_ok,
            "gmail_address": self.get_gmail_address() or "",
            "active_mode": active_mode,
            "calendar_ready": oauth_ok,
            "drive_ready": oauth_ok,
        }

    def revoke_local_tokens(self) -> None:
        """Clear local Google OAuth tokens without deleting client credentials."""
        for key in ("GOOGLE_ACCESS_TOKEN", "GOOGLE_REFRESH_TOKEN", "GOOGLE_TOKEN_EXPIRY"):
            self._store.delete_secret(key)

    def clear_app_password(self) -> None:
        """Clear stored Gmail App Password credentials from DPAPI storage."""
        for key in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"):
            self._store.delete_secret(key)

    def disconnect_all(self) -> None:
        """Disconnect both Google OAuth tokens and Gmail App Password credentials."""
        self.revoke_local_tokens()
        self.clear_app_password()

    async def start_pkce_flow(
        self,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        scopes: Sequence[str] | None = None,
        timeout_seconds: float = 120.0,
        open_browser: bool = True,
        browser_opener: Callable[[str], Any] | None = None,
        auth_url_callback: Callable[[str], Any] | None = None,
    ) -> dict[str, Any]:
        """Run loopback HTTP OAuth2 PKCE consent flow and persist encrypted tokens."""
        resolved_client_id = (client_id or self._get_val("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
        if not resolved_client_id:
            raise ValueError(
                "Missing GOOGLE_OAUTH_CLIENT_ID. Save your Google Desktop OAuth Client ID first."
            )
        if client_id and client_id.strip():
            self._store.set_secret("GOOGLE_OAUTH_CLIENT_ID", client_id.strip())

        resolved_secret = (
            client_secret
            if client_secret is not None
            else (self._get_val("GOOGLE_OAUTH_CLIENT_SECRET") or "")
        ).strip()
        if client_secret and client_secret.strip():
            self._store.set_secret("GOOGLE_OAUTH_CLIENT_SECRET", client_secret.strip())

        verifier, challenge = generate_pkce_pair()
        expected_state = secrets.token_urlsafe(24)
        loop = asyncio.get_running_loop()
        code_future: asyncio.Future[str] = loop.create_future()

        async def _handle_callback(
            reader: asyncio.StreamReader,
            writer: asyncio.StreamWriter,
        ) -> None:
            try:
                raw_line = await asyncio.wait_for(reader.readline(), timeout=5.0)
                request_line = raw_line.decode("utf-8", errors="replace").strip()
                parts = request_line.split(" ")
                target = parts[1] if len(parts) >= 2 else "/"
                parsed = urlparse(target)
                qs = parse_qs(parsed.query)
                if parsed.path != "/callback":
                    body = "<h1>Not Found</h1>"
                    resp = (
                        f"HTTP/1.1 404 Not Found\r\n"
                        f"Content-Type: text/html; charset=utf-8\r\n"
                        f"Content-Length: {len(body.encode('utf-8'))}\r\n"
                        f"Connection: close\r\n\r\n{body}"
                    )
                    writer.write(resp.encode("utf-8"))
                    await writer.drain()
                    return

                err_vals = qs.get("error")
                state_val = (qs.get("state") or [""])[0]
                code_val = (qs.get("code") or [""])[0]

                if err_vals:
                    msg = err_vals[0]
                    body = f"<h1>Authorization Cancelled</h1><p>{msg}</p>"
                    if not code_future.done():
                        code_future.set_exception(PermissionError(f"Google OAuth error: {msg}"))
                    status_line = "400 Bad Request"
                elif not hmac.compare_digest(state_val, expected_state) or not code_val:
                    body = "<h1>Invalid OAuth State</h1><p>Please retry from JARVIS.</p>"
                    if not code_future.done():
                        code_future.set_exception(
                            PermissionError("Google OAuth state verification failed.")
                        )
                    status_line = "400 Bad Request"
                else:
                    body = (
                        "<h1>JARVIS Google Workspace Connected</h1>"
                        "<p>Tokens encrypted via Windows DPAPI. You may close this tab.</p>"
                    )
                    if not code_future.done():
                        code_future.set_result(code_val)
                    status_line = "200 OK"

                encoded = body.encode("utf-8")
                headers = (
                    f"HTTP/1.1 {status_line}\r\n"
                    f"Content-Type: text/html; charset=utf-8\r\n"
                    f"Content-Length: {len(encoded)}\r\n"
                    f"Connection: close\r\n\r\n"
                ).encode("ascii")
                writer.write(headers + encoded)
                await writer.drain()
            finally:
                with contextlib.suppress(Exception):
                    writer.close()
                    await writer.wait_closed()

        server = await asyncio.start_server(_handle_callback, host="127.0.0.1", port=0)
        try:
            sockets = server.sockets or []
            if not sockets:
                raise RuntimeError("Failed to bind loopback OAuth callback server.")
            port = int(sockets[0].getsockname()[1])
            redirect_uri = f"http://127.0.0.1:{port}/callback"
            scope_str = " ".join(scopes or DEFAULT_GOOGLE_SCOPES)
            auth_query = urlencode(
                {
                    "response_type": "code",
                    "client_id": resolved_client_id,
                    "redirect_uri": redirect_uri,
                    "scope": scope_str,
                    "state": expected_state,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "access_type": "offline",
                    "prompt": "consent",
                }
            )
            auth_url = f"{GOOGLE_AUTH_URL}?{auth_query}"
            if auth_url_callback is not None:
                res = auth_url_callback(auth_url)
                if asyncio.iscoroutine(res):
                    await res
            if open_browser:
                opener = browser_opener or webbrowser.open
                await asyncio.to_thread(opener, auth_url)

            code = await asyncio.wait_for(code_future, timeout=timeout_seconds)
            return await self.exchange_code(
                code=code,
                redirect_uri=redirect_uri,
                code_verifier=verifier,
                client_id=resolved_client_id,
                client_secret=resolved_secret or None,
            )
        finally:
            server.close()
            with contextlib.suppress(Exception):
                await server.wait_closed()

    async def _post_token_with_retry(self, form: dict[str, str], *, op: str) -> dict[str, Any]:
        """POST to Google OAuth token endpoint with transient retries and clear error messages."""
        last_exc: BaseException | None = None
        resp: httpx.Response | None = None
        for attempt in range(len(RETRY_BACKOFF_SECONDS) + 1):
            try:
                async with self._http_client_factory() as client:
                    resp = await client.post(GOOGLE_TOKEN_URL, data=form)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt < len(RETRY_BACKOFF_SECONDS):
                    await asyncio.sleep(RETRY_BACKOFF_SECONDS[attempt])
                    continue
                classified = classify_error(exc, service="Google OAuth")
                raise RuntimeError(classified.format_with_hint()) from exc

            if resp.status_code in RETRYABLE_HTTP_STATUSES and attempt < len(RETRY_BACKOFF_SECONDS):
                delay = (
                    parse_retry_after(resp.headers.get("Retry-After"))
                    or RETRY_BACKOFF_SECONDS[attempt]
                )
                logger.warning(
                    "google_oauth_transient_retry",
                    operation=op,
                    status_code=resp.status_code,
                    attempt=attempt + 1,
                    delay_s=delay,
                )
                await asyncio.sleep(delay)
                continue
            break

        if resp is None:
            classified = classify_error(last_exc or "No OAuth response", service="Google OAuth")
            raise RuntimeError(classified.format_with_hint())

        if resp.status_code >= 400:
            payload: Any = None
            with contextlib.suppress(Exception):
                payload = resp.json()
            err_code = str(payload.get("error") or "") if isinstance(payload, dict) else ""
            err_desc = (
                str(payload.get("error_description") or "") if isinstance(payload, dict) else ""
            )
            detail = f"{err_code}: {err_desc}".strip(": ") or f"HTTP {resp.status_code}"
            classified = classify_error(
                f"Google OAuth {op} failed ({detail}).",
                status_code=resp.status_code,
                retry_after_header=resp.headers.get("Retry-After"),
                service="Google OAuth",
                error_payload=payload,
            )
            if classified.kind in {"auth", "permission"}:
                raise PermissionError(classified.format_with_hint())
            raise RuntimeError(classified.format_with_hint())

        data = resp.json()
        return data if isinstance(data, dict) else {}

    async def exchange_code(
        self,
        *,
        code: str,
        redirect_uri: str,
        code_verifier: str,
        client_id: str,
        client_secret: str | None = None,
    ) -> dict[str, Any]:
        """Exchange authorization code for tokens and persist encrypted DPAPI entries."""
        form: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": code_verifier,
        }
        if client_secret:
            form["client_secret"] = client_secret

        data = await self._post_token_with_retry(form, op="token exchange")

        access_token = str(data.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError("Google token endpoint did not return access_token.")

        self._store.set_secret("GOOGLE_ACCESS_TOKEN", access_token)
        refresh_token = str(data.get("refresh_token") or "").strip()
        if refresh_token:
            self._store.set_secret("GOOGLE_REFRESH_TOKEN", refresh_token)
        expires_in = int(data.get("expires_in") or 3600)
        expiry_ts = int(time.time()) + expires_in
        self._store.set_secret("GOOGLE_TOKEN_EXPIRY", str(expiry_ts))
        logger.info(
            "google_oauth_connected", has_refresh_token=bool(refresh_token), expires_in=expires_in
        )
        return {
            "connected": True,
            "has_refresh_token": bool(refresh_token or self._get_val("GOOGLE_REFRESH_TOKEN")),
            "expires_at": expiry_ts,
            "scope": str(data.get("scope", "")),
        }

    async def refresh_access_token(self) -> str:
        """Use stored GOOGLE_REFRESH_TOKEN to mint a fresh access token."""
        refresh_token = self._get_val("GOOGLE_REFRESH_TOKEN")
        client_id = self._get_val("GOOGLE_OAUTH_CLIENT_ID")
        client_secret = self._get_val("GOOGLE_OAUTH_CLIENT_SECRET")
        if not refresh_token or not client_id:
            raise PermissionError(
                "Missing GOOGLE_REFRESH_TOKEN or GOOGLE_OAUTH_CLIENT_ID for token refresh."
            )

        form: dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
        }
        if client_secret:
            form["client_secret"] = client_secret

        data = await self._post_token_with_retry(form, op="token refresh")

        access_token = str(data.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError("Google OAuth refresh returned no access_token.")

        self._store.set_secret("GOOGLE_ACCESS_TOKEN", access_token)
        expires_in = int(data.get("expires_in") or 3600)
        self._store.set_secret("GOOGLE_TOKEN_EXPIRY", str(int(time.time()) + expires_in))
        logger.info("google_oauth_refreshed", expires_in=expires_in)
        return access_token

    async def get_valid_access_token(self) -> str:
        """Return an unexpired Google access token, refreshing silently when needed."""
        token = self._get_val("GOOGLE_ACCESS_TOKEN")
        expiry_raw = self._get_val("GOOGLE_TOKEN_EXPIRY")
        refresh_token = self._get_val("GOOGLE_REFRESH_TOKEN")

        now = time.time()
        if token:
            if not expiry_raw:
                return token
            with contextlib.suppress(ValueError):
                if float(expiry_raw) > now + 60.0:
                    return token

        if refresh_token and self._get_val("GOOGLE_OAUTH_CLIENT_ID"):
            return await self.refresh_access_token()

        if token and not expiry_raw:
            return token

        raise PermissionError(
            "Google Workspace OAuth not connected. Open Plugins -> Gallery -> Google Workspace."
        )


__all__ = ["DEFAULT_GOOGLE_SCOPES", "GoogleOAuthManager", "generate_pkce_pair"]
