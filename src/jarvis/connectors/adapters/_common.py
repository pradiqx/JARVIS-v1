"""Shared helpers and security validators for built-in REST connector adapters."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import mimetypes
import re
import sys
from collections.abc import Callable
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Literal

import httpx

from jarvis.config.logging_setup import get_logger, redact_text
from jarvis.config.settings import JarvisSettings
from jarvis.connectors.gmail_imap import strip_html_text
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.core.errors import (
    RETRY_BACKOFF_SECONDS,
    RETRYABLE_HTTP_STATUSES,
    classify_error,
    parse_retry_after,
)
from jarvis.mcp_client.config import load_env_lookup
from jarvis.tools.base import sanitize_untrusted_text as escape_delimiter_tags
from jarvis.tools.builtin.web_tools import sanitize_bounded_text as sanitize_untrusted_text

logger = get_logger("jarvis.connectors.google")

_SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_SAFE_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_NOTION_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_SAFE_CAL_ID_RE = re.compile(r"^[A-Za-z0-9_.@+-]{1,120}$")
_SAFE_GOOGLE_ID_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,200}$")
_NOTION_VERSION = "2022-06-28"

_BLOCKED_DOWNLOAD_EXTS = frozenset(
    {
        ".exe",
        ".bat",
        ".cmd",
        ".ps1",
        ".vbs",
        ".js",
        ".jse",
        ".msi",
        ".scr",
        ".dll",
        ".com",
        ".pif",
        ".lnk",
        ".hta",
    }
)


def _lookup_secret(settings: JarvisSettings, key: str) -> str | None:
    val = load_env_lookup(settings.env_file_path, dpapi_path=settings.secrets_dpapi_path).get(key)
    return val.strip() if val and val.strip() else None


def _default_http_factory(timeout: float = 20.0) -> Callable[[], httpx.AsyncClient]:
    return lambda: httpx.AsyncClient(timeout=timeout, follow_redirects=False)


def resolve_http_factory(timeout: float = 20.0) -> Callable[[], httpx.AsyncClient]:
    """Resolve HTTP factory dynamically so tests patching builtin_adapters work."""
    facade = sys.modules.get("jarvis.connectors.builtin_adapters")
    factory_fn = getattr(facade, "_default_http_factory", None) if facade is not None else None
    if callable(factory_fn):
        return factory_fn(timeout=timeout)
    return _default_http_factory(timeout=timeout)


def format_google_api_error(service: str, resp: httpx.Response) -> str:
    """Parse Google REST error JSON into a concise, actionable error message."""
    payload: Any = None
    with contextlib.suppress(Exception):
        payload = resp.json()
    detail = ""
    if isinstance(payload, dict):
        err_obj = payload.get("error")
        if isinstance(err_obj, dict):
            detail = str(err_obj.get("message") or "").strip()
        elif isinstance(err_obj, str):
            detail = err_obj.strip()
    base = (
        f"{service} returned HTTP {resp.status_code}: {redact_text(detail)}"
        if detail
        else f"{service} returned HTTP {resp.status_code}."
    )
    classified = classify_error(
        base,
        status_code=resp.status_code,
        retry_after_header=resp.headers.get("Retry-After"),
        service=service,
        error_payload=payload,
    )
    return classified.format_with_hint()


async def _google_request(
    oauth: GoogleOAuthManager,
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> httpx.Response:
    token = await oauth.get_valid_access_token()
    refreshed_once = False

    for attempt in range(len(RETRY_BACKOFF_SECONDS) + 1):
        try:
            resp = await client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {token}"},
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
            if attempt < len(RETRY_BACKOFF_SECONDS):
                await asyncio.sleep(RETRY_BACKOFF_SECONDS[attempt])
                continue
            classified = classify_error(exc, service="Google Workspace")
            raise RuntimeError(classified.format_with_hint()) from exc

        if resp.status_code == 401 and not refreshed_once and oauth.is_connected():
            refreshed_once = True
            try:
                token = await oauth.refresh_access_token()
            except Exception as exc:
                logger.warning("google_oauth_refresh_failed", url=url, error=str(exc))
                raise PermissionError(
                    "Google session expired and automatic refresh failed. "
                    "Reconnect Google Workspace in Plugins -> Workspace."
                ) from exc
            resp = await client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {token}"},
            )

        if resp.status_code in RETRYABLE_HTTP_STATUSES and attempt < len(RETRY_BACKOFF_SECONDS):
            delay = (
                parse_retry_after(resp.headers.get("Retry-After"))
                or RETRY_BACKOFF_SECONDS[attempt]
            )
            logger.warning(
                "google_api_transient_retry",
                method=method,
                status_code=resp.status_code,
                attempt=attempt + 1,
                delay_s=delay,
            )
            await asyncio.sleep(delay)
            continue
        return resp

    raise RuntimeError("Google Workspace request exhausted retries.")


def _clean_external(text: str, *, max_len: int = 8000) -> str:
    """Redact secrets, bound length, and escape delimiter tags on external workspace data."""
    if not text:
        return ""
    return escape_delimiter_tags(sanitize_untrusted_text(redact_text(text), max_len=max_len))


def _check_single_line(value: str, field_name: str) -> str | None:
    if any(ch in value for ch in ("\r", "\n")):
        return f"Blocked newline characters in '{field_name}'."
    return None


def _validate_download_filename_and_path(filename: str, save_path: str) -> str | None:
    for candidate in (filename, save_path):
        clean = candidate.strip()
        if not clean:
            continue
        suffix = Path(clean).suffix.lower()
        if suffix in _BLOCKED_DOWNLOAD_EXTS:
            return f"Blocked potentially dangerous file extension '{suffix}'."
    return None


def _resolve_gmail_transport(
    oauth: GoogleOAuthManager, message_id: str = ""
) -> Literal["oauth", "imap"]:
    if message_id.strip().startswith("imap:"):
        if oauth.has_app_password():
            return "imap"
        raise PermissionError("Message ID belongs to an IMAP App Password session.")
    if oauth.is_connected():
        return "oauth"
    if oauth.has_app_password():
        return "imap"
    raise PermissionError(
        "Gmail not connected. Set GMAIL_APP_PASSWORD or complete Google OAuth2 sign-in."
    )


def _decode_b64url(raw_data: str) -> bytes:
    if not raw_data:
        return b""
    pad = "=" * ((4 - len(raw_data) % 4) % 4)
    return base64.urlsafe_b64decode(raw_data + pad)


def _extract_gmail_rest_body_and_attachments(
    payload: dict[str, Any],
) -> tuple[str, list[dict[str, Any]]]:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[dict[str, Any]] = []

    def _walk(node: dict[str, Any]) -> None:
        fname = str(node.get("filename") or "").strip()
        body_obj = node.get("body") or {}
        att_id = str(body_obj.get("attachmentId") or "").strip()
        mime = str(node.get("mimeType") or "").lower()
        raw_b64 = str(body_obj.get("data") or "")
        if fname or att_id:
            attachments.append(
                {
                    "filename": _clean_external(fname or "attachment.bin", max_len=140),
                    "mime_type": mime,
                    "size_bytes": int(body_obj.get("size") or 0),
                    "attachment_id": att_id,
                }
            )
        elif mime == "text/plain" and raw_b64:
            with contextlib.suppress(Exception):
                plain_parts.append(_decode_b64url(raw_b64).decode("utf-8", errors="replace"))
        elif mime == "text/html" and raw_b64:
            with contextlib.suppress(Exception):
                html_parts.append(_decode_b64url(raw_b64).decode("utf-8", errors="replace"))
        for child in node.get("parts") or []:
            if isinstance(child, dict):
                _walk(child)

    if isinstance(payload, dict):
        _walk(payload)

    if plain_parts:
        text = _clean_external("\n".join(plain_parts).strip(), max_len=8000)
    elif html_parts:
        text = escape_delimiter_tags(strip_html_text("\n".join(html_parts), max_len=8000))
    else:
        text = ""
    return text, attachments


def _build_mime_email(
    *,
    to: str,
    subject: str,
    body: str,
    cc: str = "",
    bcc: str = "",
    reply_to_message_id: str = "",
    attachments: list[str] | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    if to.strip():
        msg["To"] = to.strip()
    if cc.strip():
        msg["Cc"] = cc.strip()
    if bcc.strip():
        msg["Bcc"] = bcc.strip()
    msg["Subject"] = (subject or "(No subject)").strip()
    if reply_to_message_id.strip():
        msg["In-Reply-To"] = reply_to_message_id.strip()
        msg["References"] = reply_to_message_id.strip()
    msg.set_content(body)
    for raw_path in attachments or []:
        p = Path(raw_path).expanduser().resolve(strict=False)
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(f"Attachment file not found: {p}")
        ctype, _ = mimetypes.guess_type(str(p))
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    return msg


def _format_rest_message_detail(
    detail: dict[str, Any], *, full_body: bool = False
) -> dict[str, Any]:
    payload = detail.get("payload") or {}
    headers_map = {
        str(h.get("name", "")).lower(): str(h.get("value", ""))
        for h in (payload.get("headers") or [])
    }
    label_ids = [str(lb) for lb in (detail.get("labelIds") or [])]
    body_text = ""
    attachments: list[dict[str, Any]] = []
    if full_body:
        body_text, attachments = _extract_gmail_rest_body_and_attachments(payload)
    out: dict[str, Any] = {
        "id": str(detail.get("id", "")),
        "thread_id": str(detail.get("threadId", "")),
        "message_id_header": headers_map.get("message-id", ""),
        "from": _clean_external(headers_map.get("from", ""), max_len=160),
        "to": _clean_external(headers_map.get("to", ""), max_len=240),
        "cc": _clean_external(headers_map.get("cc", ""), max_len=240),
        "subject": _clean_external(headers_map.get("subject", ""), max_len=240),
        "date": _clean_external(headers_map.get("date", ""), max_len=80),
        "snippet": _clean_external(str(detail.get("snippet", "")), max_len=300),
        "unread": "UNREAD" in label_ids,
        "starred": "STARRED" in label_ids,
        "labels": label_ids,
    }
    if full_body:
        out["body"] = body_text or out["snippet"]
        out["attachments"] = attachments
    return out


async def write_bytes_async(raw_path: str, data: bytes) -> Path:
    """Write binary payload off the asyncio event loop."""

    def _write() -> Path:
        out_path = Path(raw_path).expanduser().resolve(strict=False)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
        return out_path

    return await asyncio.to_thread(_write)
