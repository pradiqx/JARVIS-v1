"""Gmail connector tools (OAuth2 REST and IMAP/SMTP backends)."""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from jarvis.connectors.adapters._common import (
    _build_mime_email,
    _check_single_line,
    _decode_b64url,
    _format_rest_message_detail,
    _google_request,
    _resolve_gmail_transport,
    _validate_download_filename_and_path,
    format_google_api_error,
    resolve_http_factory,
    write_bytes_async,
)
from jarvis.connectors.gmail_imap import ImapSmtpGmailBackend
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.core.errors import classify_error
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult
from jarvis.tools.base import sanitize_untrusted_text as escape_delimiter_tags


class GmailListArgs(BaseModel):
    query: str = Field(
        default="", max_length=300, description="Optional Gmail search query (e.g. 'is:unread')."
    )
    label: str = Field(
        default="INBOX",
        description="Mailbox label/folder (INBOX, UNREAD, STARRED, SENT, DRAFTS, ALL, TRASH).",
    )
    max_results: int = Field(default=10, ge=1, le=25)


class GmailListTool(BaseTool):
    name = "conn_gmail_list"
    description = "List/search emails in the connected Gmail inbox (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = GmailListArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    async def execute(self, args: GmailListArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth)
            if transport == "imap":
                messages = await self._imap.list_messages(
                    query=args.query, label=args.label, max_results=args.max_results
                )
                return ToolResult(
                    success=True,
                    data={"count": len(messages), "transport": "imap", "messages": messages},
                )

            async with self._http_factory() as client:
                params: dict[str, Any] = {"maxResults": args.max_results}
                if args.query.strip():
                    params["q"] = args.query.strip()
                lbl = args.label.strip().upper()
                if lbl == "DRAFTS":
                    lbl = "DRAFT"
                if lbl and lbl != "ALL":
                    params["labelIds"] = lbl
                list_resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                    params=params,
                )
                if list_resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=format_google_api_error("Gmail", list_resp)
                    )
                msg_refs = (list_resp.json().get("messages") or [])[: args.max_results]
                messages: list[dict[str, Any]] = []
                for ref in msg_refs:
                    mid = str(ref.get("id", ""))
                    if not mid:
                        continue
                    det_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}",
                        params={
                            "format": "metadata",
                            "metadataHeaders": ["From", "Subject", "Date"],
                        },
                    )
                    if det_resp.status_code >= 400:
                        continue
                    messages.append(_format_rest_message_detail(det_resp.json(), full_body=False))
            return ToolResult(
                success=True,
                data={"count": len(messages), "transport": "oauth", "messages": messages},
            )
        except Exception as exc:
            return ToolResult(
                success=False, error=classify_error(exc, service="Gmail").format_with_hint()
            )


class GmailReadArgs(BaseModel):
    message_id: str = Field(..., min_length=1, max_length=200)
    include_thread: bool = Field(
        default=False, description="Also load full thread messages when supported."
    )
    save_attachment_name: str = Field(
        default="", description="Attachment filename to extract from this email."
    )
    save_path: str = Field(
        default="",
        description="Destination path inside an allowed folder when saving an attachment.",
    )


class GmailReadTool(BaseTool):
    name = "conn_gmail_read"
    description = (
        "Read a full Gmail message/thread (`Tier 1 SAFE`) or save a safe attachment "
        "inside an allowed workspace folder (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GmailReadArgs
    path_arg_names = ("save_path",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def effective_risk_tier(self, args: GmailReadArgs) -> RiskTier:
        if args.save_attachment_name.strip() or args.save_path.strip():
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GmailReadArgs) -> str | None:
        if err := _check_single_line(args.message_id, "message_id"):
            return err
        att_name = args.save_attachment_name.strip()
        save_to = args.save_path.strip()
        if bool(att_name) != bool(save_to):
            return "Provide both 'save_attachment_name' and 'save_path' to save an attachment."
        return _validate_download_filename_and_path(att_name, save_to)

    async def execute(self, args: GmailReadArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth, args.message_id)
            att_name = args.save_attachment_name.strip()
            save_to = args.save_path.strip()

            if transport == "imap":
                detail = await self._imap.read_message(args.message_id)
                detail["body"] = escape_delimiter_tags(detail.get("body", ""))
                saved_info: dict[str, Any] | None = None
                if att_name and save_to:
                    raw = await self._imap.extract_attachment(args.message_id, att_name)
                    out_path = await self._write_bytes_async(save_to, raw)
                    saved_info = {
                        "filename": att_name,
                        "saved_path": str(out_path),
                        "bytes": len(raw),
                    }
                if saved_info:
                    detail["saved_attachment"] = saved_info
                detail["transport"] = "imap"
                return ToolResult(success=True, data=detail)

            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{args.message_id.strip()}",
                    params={"format": "full"},
                )
                if resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=format_google_api_error("Gmail", resp)
                    )
                detail = _format_rest_message_detail(resp.json(), full_body=True)
                if args.include_thread and detail.get("thread_id"):
                    th_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/threads/{detail['thread_id']}",
                        params={"format": "full"},
                    )
                    if th_resp.status_code < 400:
                        detail["thread_messages"] = [
                            _format_rest_message_detail(m, full_body=True)
                            for m in (th_resp.json().get("messages") or [])[:12]
                        ]
                if att_name and save_to:
                    match = next(
                        (
                            a
                            for a in detail.get("attachments", [])
                            if str(a.get("filename", "")).lower() == att_name.lower()
                        ),
                        None,
                    )
                    if match is None or not match.get("attachment_id"):
                        return ToolResult(
                            success=False, error=f"Attachment '{att_name}' not found on message."
                        )
                    att_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        (
                            "https://gmail.googleapis.com/gmail/v1/users/me/messages/"
                            f"{args.message_id.strip()}/attachments/{match['attachment_id']}"
                        ),
                    )
                    if att_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Gmail Attachment", att_resp),
                        )
                    raw = _decode_b64url(str(att_resp.json().get("data") or ""))
                    out_path = await self._write_bytes_async(save_to, raw)
                    detail["saved_attachment"] = {
                        "filename": match["filename"],
                        "saved_path": str(out_path),
                        "bytes": len(raw),
                    }
            detail["transport"] = "oauth"
            return ToolResult(success=True, data=detail)
        except Exception as exc:
            return ToolResult(
                success=False, error=classify_error(exc, service="Gmail").format_with_hint()
            )

    @staticmethod
    async def _write_bytes_async(raw_path: str, data: bytes) -> Path:
        return await write_bytes_async(raw_path, data)


class GmailSendArgs(BaseModel):
    to: str = Field(..., min_length=3, max_length=500)
    subject: str = Field(..., min_length=1, max_length=240)
    body: str = Field(..., min_length=1, max_length=12000)
    cc: str = Field(default="", max_length=500)
    bcc: str = Field(default="", max_length=500)
    reply_to_message_id: str = Field(default="", max_length=200)
    thread_id: str = Field(default="", max_length=200)
    attachments: list[str] = Field(default_factory=list, max_length=5)


class GmailSendTool(BaseTool):
    name = "conn_gmail_send"
    description = "Send or reply to an email via connected Gmail account (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = GmailSendArgs
    path_arg_names = ("attachments",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def validate_safety(self, args: GmailSendArgs) -> str | None:
        for fname, val in (
            ("to", args.to),
            ("cc", args.cc),
            ("bcc", args.bcc),
            ("subject", args.subject),
            ("reply_to_message_id", args.reply_to_message_id),
            ("thread_id", args.thread_id),
        ):
            if err := _check_single_line(val, fname):
                return err
        return None

    async def execute(self, args: GmailSendArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth)
            if transport == "imap":
                res = await self._imap.send_message(
                    to=args.to,
                    subject=args.subject,
                    body=args.body,
                    cc=args.cc,
                    bcc=args.bcc,
                    reply_to_message_id=args.reply_to_message_id,
                    attachments=list(args.attachments),
                )
                return ToolResult(success=True, data={**res, "transport": "imap"})

            msg = _build_mime_email(
                to=args.to,
                subject=args.subject,
                body=args.body,
                cc=args.cc,
                bcc=args.bcc,
                reply_to_message_id=args.reply_to_message_id,
                attachments=list(args.attachments),
            )
            raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            payload: dict[str, Any] = {"raw": raw_b64}
            if args.thread_id.strip():
                payload["threadId"] = args.thread_id.strip()
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "POST",
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                    json_body=payload,
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=format_google_api_error("Gmail Send", resp)
                )
            return ToolResult(
                success=True,
                data={"id": resp.json().get("id"), "sent": True, "transport": "oauth"},
            )
        except Exception as exc:
            return ToolResult(
                success=False, error=classify_error(exc, service="Gmail").format_with_hint()
            )


class GmailDraftArgs(BaseModel):
    action: Literal["list", "get", "create", "update", "send", "delete"] = "list"
    draft_id: str = Field(default="", max_length=200)
    to: str = Field(default="", max_length=500)
    subject: str = Field(default="", max_length=240)
    body: str = Field(default="", max_length=12000)
    cc: str = Field(default="", max_length=500)
    bcc: str = Field(default="", max_length=500)
    max_results: int = Field(default=10, ge=1, le=25)
    attachments: list[str] = Field(default_factory=list, max_length=5)


class GmailDraftTool(BaseTool):
    name = "conn_gmail_draft"
    description = (
        "List, read, create, or update Gmail drafts (`Tier 1 SAFE`), send a draft "
        "(`Tier 2 CONFIRM`), or permanently delete a draft (`Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GmailDraftArgs
    path_arg_names = ("attachments",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def effective_risk_tier(self, args: GmailDraftArgs) -> RiskTier:
        if args.action == "delete":
            return RiskTier.RESTRICTED
        if args.action == "send":
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GmailDraftArgs) -> str | None:
        for fname, val in (
            ("draft_id", args.draft_id),
            ("to", args.to),
            ("cc", args.cc),
            ("bcc", args.bcc),
            ("subject", args.subject),
        ):
            if err := _check_single_line(val, fname):
                return err
        if args.action in {"get", "update", "send", "delete"} and not args.draft_id.strip():
            return f"'draft_id' is required for action '{args.action}'."
        if args.action in {"create", "update"} and not (
            args.to.strip() or args.subject.strip() or args.body.strip()
        ):
            return "Provide recipient, subject, or body when saving a draft."
        return None

    async def execute(self, args: GmailDraftArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth, args.draft_id)
            if transport == "imap":
                if args.action == "list":
                    drafts = await self._imap.list_drafts(max_results=args.max_results)
                    return ToolResult(
                        success=True,
                        data={"count": len(drafts), "transport": "imap", "drafts": drafts},
                    )
                if args.action == "get":
                    detail = await self._imap.read_message(args.draft_id)
                    detail["body"] = escape_delimiter_tags(detail.get("body", ""))
                    return ToolResult(success=True, data={**detail, "transport": "imap"})
                if args.action in {"create", "update"}:
                    res = await self._imap.save_draft(
                        to=args.to, subject=args.subject, body=args.body, cc=args.cc, bcc=args.bcc
                    )
                    return ToolResult(success=True, data={**res, "transport": "imap"})
                if args.action == "send":
                    detail = await self._imap.read_message(args.draft_id)
                    res = await self._imap.send_message(
                        to=args.to or detail.get("to", ""),
                        subject=args.subject or detail.get("subject", ""),
                        body=args.body or detail.get("body", ""),
                        cc=args.cc or detail.get("cc", ""),
                        bcc=args.bcc,
                        attachments=list(args.attachments),
                    )
                    await self._imap.modify_message(args.draft_id, "delete")
                    return ToolResult(success=True, data={**res, "transport": "imap"})
                res = await self._imap.modify_message(args.draft_id, "delete")
                return ToolResult(success=True, data={**res, "deleted": True, "transport": "imap"})

            async with self._http_factory() as client:
                base = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
                if args.action == "list":
                    l_resp = await _google_request(
                        self._oauth, client, "GET", base, params={"maxResults": args.max_results}
                    )
                    if l_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Gmail Drafts", l_resp),
                        )
                    items: list[dict[str, Any]] = []
                    for ref in (l_resp.json().get("drafts") or [])[: args.max_results]:
                        did = str(ref.get("id", ""))
                        if not did:
                            continue
                        d_resp = await _google_request(self._oauth, client, "GET", f"{base}/{did}")
                        if d_resp.status_code >= 400:
                            continue
                        d_json = d_resp.json()
                        msg_info = _format_rest_message_detail(
                            d_json.get("message") or {}, full_body=False
                        )
                        items.append({"draft_id": did, **msg_info})
                    return ToolResult(
                        success=True,
                        data={"count": len(items), "transport": "oauth", "drafts": items},
                    )
                if args.action == "get":
                    g_resp = await _google_request(
                        self._oauth, client, "GET", f"{base}/{args.draft_id.strip()}"
                    )
                    if g_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Gmail Draft", g_resp),
                        )
                    msg_info = _format_rest_message_detail(
                        g_resp.json().get("message") or {}, full_body=True
                    )
                    return ToolResult(
                        success=True,
                        data={"draft_id": args.draft_id.strip(), **msg_info, "transport": "oauth"},
                    )
                if args.action in {"create", "update"}:
                    msg = _build_mime_email(
                        to=args.to,
                        subject=args.subject,
                        body=args.body,
                        cc=args.cc,
                        bcc=args.bcc,
                        attachments=list(args.attachments),
                    )
                    raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
                    method = "POST" if args.action == "create" else "PUT"
                    url = base if args.action == "create" else f"{base}/{args.draft_id.strip()}"
                    s_resp = await _google_request(
                        self._oauth, client, method, url, json_body={"message": {"raw": raw_b64}}
                    )
                    if s_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Gmail Draft Save", s_resp),
                        )
                    return ToolResult(
                        success=True,
                        data={
                            "draft_id": str(s_resp.json().get("id") or ""),
                            "saved": True,
                            "transport": "oauth",
                        },
                    )
                if args.action == "send":
                    snd = await _google_request(
                        self._oauth,
                        client,
                        "POST",
                        f"{base}/send",
                        json_body={"id": args.draft_id.strip()},
                    )
                    if snd.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Gmail Draft Send", snd),
                        )
                    return ToolResult(
                        success=True,
                        data={
                            "id": str(snd.json().get("id") or ""),
                            "sent": True,
                            "transport": "oauth",
                        },
                    )
                d_del = await _google_request(
                    self._oauth, client, "DELETE", f"{base}/{args.draft_id.strip()}"
                )
                if d_del.status_code >= 400:
                    return ToolResult(
                        success=False,
                        error=format_google_api_error("Gmail Draft Delete", d_del),
                    )
                return ToolResult(
                    success=True,
                    data={"draft_id": args.draft_id.strip(), "deleted": True, "transport": "oauth"},
                )
        except Exception as exc:
            return ToolResult(
                success=False, error=classify_error(exc, service="Gmail").format_with_hint()
            )


class GmailModifyArgs(BaseModel):
    message_id: str = Field(..., min_length=1, max_length=200)
    action: Literal[
        "mark_read",
        "mark_unread",
        "star",
        "unstar",
        "archive",
        "add_label",
        "remove_label",
        "trash",
        "delete",
    ]
    label_name: str = Field(default="", max_length=120)


class GmailModifyTool(BaseTool):
    name = "conn_gmail_modify"
    description = (
        "Triage Gmail messages (`mark_read`, `mark_unread`, `star`, `unstar`, `archive`, "
        "`add_label`, `remove_label` = `Tier 2 CONFIRM`; `trash`, `delete` = `Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = GmailModifyArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def effective_risk_tier(self, args: GmailModifyArgs) -> RiskTier:
        if args.action in {"trash", "delete"}:
            return RiskTier.RESTRICTED
        return RiskTier.CONFIRM

    def validate_safety(self, args: GmailModifyArgs) -> str | None:
        if err := _check_single_line(args.message_id, "message_id"):
            return err
        if err := _check_single_line(args.label_name, "label_name"):
            return err
        if args.action in {"add_label", "remove_label"} and not args.label_name.strip():
            return f"'label_name' is required for '{args.action}'."
        return None

    async def execute(self, args: GmailModifyArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth, args.message_id)
            if transport == "imap":
                res = await self._imap.modify_message(args.message_id, args.action, args.label_name)
                return ToolResult(success=True, data={**res, "transport": "imap"})

            mid = args.message_id.strip()
            async with self._http_factory() as client:
                if args.action == "trash":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "POST",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}/trash",
                    )
                elif args.action == "delete":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "DELETE",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}",
                    )
                else:
                    add_ids: list[str] = []
                    remove_ids: list[str] = []
                    if args.action == "mark_read":
                        remove_ids.append("UNREAD")
                    elif args.action == "mark_unread":
                        add_ids.append("UNREAD")
                    elif args.action == "star":
                        add_ids.append("STARRED")
                    elif args.action == "unstar":
                        remove_ids.append("STARRED")
                    elif args.action == "archive":
                        remove_ids.append("INBOX")
                    elif args.action in {"add_label", "remove_label"}:
                        lbl_id = await self._resolve_label_id(
                            client,
                            args.label_name.strip(),
                            create_missing=(args.action == "add_label"),
                        )
                        if args.action == "add_label":
                            add_ids.append(lbl_id)
                        else:
                            remove_ids.append(lbl_id)
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "POST",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}/modify",
                        json_body={"addLabelIds": add_ids, "removeLabelIds": remove_ids},
                    )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=format_google_api_error("Gmail Modify", resp)
                )
            return ToolResult(
                success=True,
                data={"id": mid, "action": args.action, "updated": True, "transport": "oauth"},
            )
        except Exception as exc:
            return ToolResult(
                success=False, error=classify_error(exc, service="Gmail").format_with_hint()
            )

    async def _resolve_label_id(
        self, client: httpx.AsyncClient, label_name: str, *, create_missing: bool
    ) -> str:
        l_resp = await _google_request(
            self._oauth, client, "GET", "https://gmail.googleapis.com/gmail/v1/users/me/labels"
        )
        if l_resp.status_code < 400:
            for item in l_resp.json().get("labels") or []:
                if (
                    str(item.get("name", "")).lower() == label_name.lower()
                    or str(item.get("id", "")).lower() == label_name.lower()
                ):
                    return str(item["id"])
        if create_missing:
            c_resp = await _google_request(
                self._oauth,
                client,
                "POST",
                "https://gmail.googleapis.com/gmail/v1/users/me/labels",
                json_body={"name": label_name},
            )
            if c_resp.status_code < 400 and c_resp.json().get("id"):
                return str(c_resp.json()["id"])
        return label_name
