"""Stdlib IMAP4_SSL / SMTP_SSL Gmail backend using Gmail 16-char App Passwords."""

from __future__ import annotations

import asyncio
import contextlib
import email
import imaplib
import mimetypes
import smtplib
import time
from collections.abc import Callable
from email.header import decode_header
from email.message import EmailMessage, Message
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from jarvis.config.logging_setup import redact_text
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.tools.builtin.web_tools import sanitize_bounded_text

_IMAP_FOLDER_MAP = {
    "INBOX": "INBOX",
    "UNREAD": "INBOX",
    "STARRED": '"[Gmail]/Starred"',
    "SENT": '"[Gmail]/Sent Mail"',
    "DRAFTS": '"[Gmail]/Drafts"',
    "ALL": '"[Gmail]/All Mail"',
    "TRASH": '"[Gmail]/Trash"',
}


def _decode_mime_header(raw: str | None) -> str:
    if not raw:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(raw):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts)


def strip_html_text(html: str, *, max_len: int = 8000) -> str:
    """Convert untrusted HTML email body cleanly into bounded plain text."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "noscript"]):
        tag.decompose()
    lines = [ln.strip() for ln in soup.get_text("\n").splitlines()]
    compact = "\n".join(ln for ln in lines if ln)
    return sanitize_bounded_text(redact_text(compact), max_len=max_len)


def _extract_body_and_attachments(msg: Message) -> tuple[str, list[dict[str, Any]]]:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[dict[str, Any]] = []

    if msg.is_multipart():
        for part in msg.walk():
            cdisp = str(part.get("Content-Disposition") or "").lower()
            ctype = str(part.get_content_type() or "").lower()
            fname = _decode_mime_header(part.get_filename())
            if fname or "attachment" in cdisp:
                payload = part.get_payload(decode=True) or b""
                attachments.append(
                    {
                        "filename": sanitize_bounded_text(fname or "attachment.bin", max_len=140),
                        "mime_type": ctype,
                        "size_bytes": len(payload),
                    }
                )
                continue
            if ctype == "text/plain":
                raw = part.get_payload(decode=True)
                if isinstance(raw, bytes):
                    cs = part.get_content_charset() or "utf-8"
                    plain_parts.append(raw.decode(cs, errors="replace"))
            elif ctype == "text/html":
                raw = part.get_payload(decode=True)
                if isinstance(raw, bytes):
                    cs = part.get_content_charset() or "utf-8"
                    html_parts.append(raw.decode(cs, errors="replace"))
    else:
        ctype = str(msg.get_content_type() or "").lower()
        raw = msg.get_payload(decode=True)
        if isinstance(raw, bytes):
            text = raw.decode(msg.get_content_charset() or "utf-8", errors="replace")
            if ctype == "text/html":
                html_parts.append(text)
            else:
                plain_parts.append(text)

    if plain_parts:
        body = sanitize_bounded_text(redact_text("\n".join(plain_parts).strip()), max_len=8000)
    elif html_parts:
        body = strip_html_text("\n".join(html_parts), max_len=8000)
    else:
        body = ""
    return body, attachments


def _validate_single_line(val: str, field_name: str) -> str:
    if any(ch in val for ch in ("\r", "\n")):
        raise ValueError(f"Blocked newline characters in '{field_name}'.")
    return val.strip()


class ImapSmtpGmailBackend:
    """Thread-offloaded Gmail IMAP4_SSL + SMTP_SSL adapter for App Password accounts."""

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        imap_factory: Callable[[], Any] | None = None,
        smtp_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._oauth = oauth
        self._imap_factory = imap_factory or (lambda: imaplib.IMAP4_SSL("imap.gmail.com", 993))
        self._smtp_factory = smtp_factory or (lambda: smtplib.SMTP_SSL("smtp.gmail.com", 465))

    def _require_creds(self) -> tuple[str, str]:
        addr = self._oauth.get_gmail_address()
        pw = self._oauth.get_app_password()
        if not addr or not pw:
            raise PermissionError(
                "Gmail App Password not configured. Save GMAIL_ADDRESS and GMAIL_APP_PASSWORD."
            )
        return addr, pw

    def _open_imap(self, mailbox: str = "INBOX", *, readonly: bool = True) -> Any:
        addr, pw = self._require_creds()
        conn = self._imap_factory()
        conn.login(addr, pw)
        folder = _IMAP_FOLDER_MAP.get(mailbox.upper(), mailbox)
        status, _ = conn.select(folder, readonly=readonly)
        if status != "OK":
            conn.logout()
            raise RuntimeError(f"Could not select Gmail folder '{folder}'.")
        return conn

    async def list_messages(
        self,
        *,
        query: str = "",
        label: str = "INBOX",
        max_results: int = 10,
    ) -> list[dict[str, Any]]:
        clean_q = _validate_single_line(query, "query")
        clean_label = _validate_single_line(label or "INBOX", "label").upper()

        def _sync() -> list[dict[str, Any]]:
            conn = self._open_imap(clean_label or "INBOX", readonly=True)
            try:
                criteria: list[str] = []
                if clean_label == "UNREAD" or "is:unread" in clean_q.lower():
                    criteria.append("UNSEEN")
                q_text = clean_q.replace("is:unread", "").strip()
                if q_text:
                    criteria.append(f'TEXT "{q_text.replace(chr(34), "")}"')
                if not criteria:
                    criteria.append("ALL")
                status, data = conn.uid("SEARCH", None, *criteria)
                if status != "OK" or not data or not data[0]:
                    return []
                uids = data[0].split()[-max_results:][::-1]
                items: list[dict[str, Any]] = []
                for uid_b in uids:
                    uid = uid_b.decode("ascii", errors="ignore")
                    f_st, f_data = conn.uid("FETCH", uid, "(FLAGS BODY.PEEK[])")
                    if f_st != "OK" or not f_data:
                        continue
                    raw_msg: bytes | None = None
                    flags_txt = ""
                    for item in f_data:
                        if isinstance(item, tuple):
                            flags_txt = item[0].decode("utf-8", errors="ignore")
                            raw_msg = item[1]
                            break
                    if not raw_msg:
                        continue
                    parsed = email.message_from_bytes(raw_msg)
                    body_txt, _ = _extract_body_and_attachments(parsed)
                    snippet = sanitize_bounded_text(body_txt.replace("\n", " "), max_len=240)
                    items.append(
                        {
                            "id": f"imap:{clean_label}:{uid}",
                            "thread_id": sanitize_bounded_text(
                                str(parsed.get("Message-ID") or uid), max_len=120
                            ),
                            "from": sanitize_bounded_text(
                                redact_text(_decode_mime_header(parsed.get("From"))), max_len=160
                            ),
                            "subject": sanitize_bounded_text(
                                redact_text(_decode_mime_header(parsed.get("Subject"))), max_len=240
                            ),
                            "date": sanitize_bounded_text(
                                str(parsed.get("Date") or ""), max_len=80
                            ),
                            "snippet": snippet,
                            "unread": "\\Seen" not in flags_txt,
                            "starred": "\\Flagged" in flags_txt,
                            "labels": [clean_label],
                        }
                    )
                return items
            finally:
                with_suppress_logout(conn)

        return await asyncio.to_thread(_sync)

    async def read_message(self, message_id: str) -> dict[str, Any]:
        folder, uid = _parse_imap_id(message_id)

        def _sync() -> dict[str, Any]:
            conn = self._open_imap(folder, readonly=True)
            try:
                f_st, f_data = conn.uid("FETCH", uid, "(FLAGS BODY.PEEK[])")
                if f_st != "OK" or not f_data:
                    raise KeyError(f"Email UID '{uid}' not found in '{folder}'.")
                raw_msg: bytes | None = None
                flags_txt = ""
                for item in f_data:
                    if isinstance(item, tuple):
                        flags_txt = item[0].decode("utf-8", errors="ignore")
                        raw_msg = item[1]
                        break
                if not raw_msg:
                    raise KeyError(f"Email body unavailable for '{uid}'.")
                parsed = email.message_from_bytes(raw_msg)
                body_txt, attachments = _extract_body_and_attachments(parsed)
                return {
                    "id": f"imap:{folder}:{uid}",
                    "thread_id": sanitize_bounded_text(
                        str(parsed.get("Message-ID") or uid), max_len=120
                    ),
                    "message_id_header": str(parsed.get("Message-ID") or ""),
                    "from": sanitize_bounded_text(
                        redact_text(_decode_mime_header(parsed.get("From"))), max_len=160
                    ),
                    "to": sanitize_bounded_text(
                        redact_text(_decode_mime_header(parsed.get("To"))), max_len=240
                    ),
                    "cc": sanitize_bounded_text(
                        redact_text(_decode_mime_header(parsed.get("Cc"))), max_len=240
                    ),
                    "subject": sanitize_bounded_text(
                        redact_text(_decode_mime_header(parsed.get("Subject"))), max_len=240
                    ),
                    "date": sanitize_bounded_text(str(parsed.get("Date") or ""), max_len=80),
                    "unread": "\\Seen" not in flags_txt,
                    "starred": "\\Flagged" in flags_txt,
                    "body": body_txt,
                    "attachments": attachments,
                }
            finally:
                with_suppress_logout(conn)

        return await asyncio.to_thread(_sync)

    async def extract_attachment(self, message_id: str, attachment_name: str) -> bytes:
        folder, uid = _parse_imap_id(message_id)
        wanted = attachment_name.strip().lower()

        def _sync() -> bytes:
            conn = self._open_imap(folder, readonly=True)
            try:
                f_st, f_data = conn.uid("FETCH", uid, "(BODY.PEEK[])")
                if f_st != "OK" or not f_data:
                    raise KeyError(f"Email '{uid}' not found.")
                for item in f_data:
                    if isinstance(item, tuple):
                        parsed = email.message_from_bytes(item[1])
                        for part in parsed.walk():
                            fname = _decode_mime_header(part.get_filename()).strip().lower()
                            if fname and fname == wanted:
                                raw = part.get_payload(decode=True)
                                if isinstance(raw, bytes):
                                    return raw
                raise KeyError(f"Attachment '{attachment_name}' not found.")
            finally:
                with_suppress_logout(conn)

        return await asyncio.to_thread(_sync)

    async def send_message(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        cc: str = "",
        bcc: str = "",
        reply_to_message_id: str = "",
        attachments: list[str] | None = None,
    ) -> dict[str, Any]:
        addr, pw = self._require_creds()
        msg = _build_outbound_email(
            sender=addr,
            to=to,
            subject=subject,
            body=body,
            cc=cc,
            bcc=bcc,
            reply_to_message_id=reply_to_message_id,
            attachments=attachments,
        )

        def _sync() -> None:
            smtp = self._smtp_factory()
            try:
                smtp.login(addr, pw)
                smtp.send_message(msg)
            finally:
                with_suppress_quit(smtp)

        await asyncio.to_thread(_sync)
        return {"id": str(msg.get("Message-ID") or f"smtp:{int(time.time())}"), "sent": True}

    async def list_drafts(self, max_results: int = 10) -> list[dict[str, Any]]:
        return await self.list_messages(label="DRAFTS", max_results=max_results)

    async def save_draft(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        cc: str = "",
        bcc: str = "",
    ) -> dict[str, Any]:
        addr, _pw = self._require_creds()
        msg = _build_outbound_email(sender=addr, to=to, subject=subject, body=body, cc=cc, bcc=bcc)

        def _sync() -> None:
            conn = self._open_imap("DRAFTS", readonly=False)
            try:
                st, _ = conn.append(
                    _IMAP_FOLDER_MAP["DRAFTS"],
                    "\\Draft",
                    imaplib.Time2Internaldate(time.time()),
                    msg.as_bytes(),
                )
                if st != "OK":
                    raise RuntimeError("Failed saving IMAP draft.")
            finally:
                with_suppress_logout(conn)

        await asyncio.to_thread(_sync)
        return {"saved": True, "subject": subject.strip()}

    async def modify_message(
        self, message_id: str, action: str, label_name: str = ""
    ) -> dict[str, Any]:
        folder, uid = _parse_imap_id(message_id)
        act = action.lower().strip()

        def _sync() -> dict[str, Any]:
            conn = self._open_imap(folder, readonly=False)
            try:
                if act == "mark_read":
                    conn.uid("STORE", uid, "+FLAGS", "(\\Seen)")
                elif act == "mark_unread":
                    conn.uid("STORE", uid, "-FLAGS", "(\\Seen)")
                elif act == "star":
                    conn.uid("STORE", uid, "+FLAGS", "(\\Flagged)")
                elif act == "unstar":
                    conn.uid("STORE", uid, "-FLAGS", "(\\Flagged)")
                elif act == "archive":
                    conn.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                    conn.expunge()
                elif act == "trash":
                    conn.uid("COPY", uid, _IMAP_FOLDER_MAP["TRASH"])
                    conn.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                    conn.expunge()
                elif act == "delete":
                    conn.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                    conn.expunge()
                elif act in {"add_label", "remove_label"} and label_name.strip():
                    clean_lbl = _validate_single_line(label_name, "label_name")
                    op = "+X-GM-LABELS" if act == "add_label" else "-X-GM-LABELS"
                    conn.uid("STORE", uid, op, f'("{clean_lbl}")')
                return {"id": message_id, "action": act, "updated": True}
            finally:
                with_suppress_logout(conn)

        return await asyncio.to_thread(_sync)


def _parse_imap_id(raw_id: str) -> tuple[str, str]:
    cleaned = raw_id.strip()
    if cleaned.startswith("imap:"):
        parts = cleaned.split(":", 2)
        if len(parts) == 3:
            return parts[1] or "INBOX", parts[2]
    return "INBOX", cleaned


def _build_outbound_email(
    *,
    sender: str,
    to: str,
    subject: str,
    body: str,
    cc: str = "",
    bcc: str = "",
    reply_to_message_id: str = "",
    attachments: list[str] | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    if sender:
        msg["From"] = _validate_single_line(sender, "from")
    if to.strip():
        msg["To"] = _validate_single_line(to, "to")
    if cc.strip():
        msg["Cc"] = _validate_single_line(cc, "cc")
    if bcc.strip():
        msg["Bcc"] = _validate_single_line(bcc, "bcc")
    msg["Subject"] = _validate_single_line(subject or "(No subject)", "subject")
    if reply_to_message_id.strip():
        ref = _validate_single_line(reply_to_message_id, "reply_to_message_id")
        msg["In-Reply-To"] = ref
        msg["References"] = ref
    msg.set_content(body)

    for raw_path in attachments or []:
        p = Path(raw_path).expanduser().resolve(strict=False)
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(f"Attachment file not found: {p}")
        ctype, _ = mimetypes.guess_type(str(p))
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    return msg


def with_suppress_logout(conn: Any) -> None:
    with contextlib.suppress(Exception):
        conn.logout()


def with_suppress_quit(smtp: Any) -> None:
    with contextlib.suppress(Exception):
        smtp.quit()


__all__ = ["ImapSmtpGmailBackend", "strip_html_text"]
