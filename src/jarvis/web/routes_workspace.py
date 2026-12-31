"""Google Workspace (Gmail, Calendar, Drive, Contacts, Tasks) dashboard API routes."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from jarvis.config.settings import save_user_settings
from jarvis.connectors.telegram_gateway import save_telegram_bot_token
from jarvis.tools.base import ToolCallPayload

if TYPE_CHECKING:
    from jarvis.web.server import WebControlServer


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def build_workspace_routes(panel: WebControlServer) -> list[Route]:
    """Build Starlette routes for Gmail, Calendar, Drive, Contacts, and Tasks."""
    mgr = panel.session_manager

    async def _run_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
        call = ToolCallPayload(
            call_id=f"ws-{uuid4().hex[:10]}",
            name=name,
            args=args,
        )
        res = await mgr.tool_executor.execute_batch([call])
        return res[0].response if res else {"success": False, "error": "No tool response."}

    async def workspace_status(_request: Request) -> Response:
        statuses = mgr.connector_manager.list_gallery_statuses()
        gw = next((s for s in statuses if s["id"] == "google_workspace"), {})
        auth_status = mgr.connector_manager.oauth_manager.get_auth_status()
        return JSONResponse(
            {
                "enabled": bool(gw.get("enabled", False)),
                "configured": bool(gw.get("configured", False)),
                "tools_registered": list(gw.get("tools", [])),
                **auth_status,
            }
        )

    async def list_gmail_messages(request: Request) -> Response:
        q = request.query_params.get("q", "").strip()
        label = request.query_params.get("label", "INBOX").strip() or "INBOX"
        try:
            max_results = max(1, min(25, int(request.query_params.get("max_results", "15"))))
        except ValueError:
            max_results = 15
        payload = await _run_tool(
            "conn_gmail_list",
            {"query": q, "label": label, "max_results": max_results},
        )
        return JSONResponse(payload)

    async def read_gmail_message(request: Request) -> Response:
        mid = str(request.path_params.get("message_id") or "").strip()
        include_thread = request.query_params.get("include_thread", "").lower() in {"1", "true"}
        payload = await _run_tool(
            "conn_gmail_read",
            {"message_id": mid, "include_thread": include_thread},
        )
        return JSONResponse(payload)

    async def save_gmail_attachment(request: Request) -> Response:
        body = await _json_body(request)
        mid = str(body.get("message_id") or "").strip()
        att_name = str(body.get("attachment_name") or "").strip()
        save_path = str(body.get("save_path") or "").strip()
        if not save_path and att_name:
            safe_fname = att_name.replace("/", "_").replace("\\", "_")
            save_path = str(mgr.settings.data_path / "downloads" / safe_fname)
        payload = await _run_tool(
            "conn_gmail_read",
            {
                "message_id": mid,
                "save_attachment_name": att_name,
                "save_path": save_path,
            },
        )
        if payload.get("success") and body.get("index_to_rag"):
            saved_p = str((payload.get("saved_attachment") or {}).get("saved_path") or "")
            if saved_p:
                with contextlib.suppress(Exception):
                    summary = await mgr.rag_manager.index_path(saved_p, recursive=False)
                    payload["rag_indexed_chunks"] = summary.total_chunks
        return JSONResponse(payload)

    async def list_gmail_drafts(request: Request) -> Response:
        try:
            max_results = max(1, min(25, int(request.query_params.get("max_results", "10"))))
        except ValueError:
            max_results = 10
        payload = await _run_tool(
            "conn_gmail_draft",
            {"action": "list", "max_results": max_results},
        )
        return JSONResponse(payload)

    async def manage_gmail_draft(request: Request) -> Response:
        body = await _json_body(request)
        args: dict[str, Any] = {
            "action": str(body.get("action") or "create").strip().lower(),
            "draft_id": str(body.get("draft_id") or "").strip(),
            "to": str(body.get("to") or "").strip(),
            "subject": str(body.get("subject") or "").strip(),
            "body": str(body.get("body") or ""),
            "cc": str(body.get("cc") or "").strip(),
            "bcc": str(body.get("bcc") or "").strip(),
        }
        if isinstance(body.get("attachments"), list):
            args["attachments"] = [str(x) for x in body["attachments"][:5] if str(x).strip()]
        payload = await _run_tool("conn_gmail_draft", args)
        return JSONResponse(payload)

    async def send_gmail(request: Request) -> Response:
        body = await _json_body(request)
        args: dict[str, Any] = {
            "to": str(body.get("to") or "").strip(),
            "subject": str(body.get("subject") or "").strip(),
            "body": str(body.get("body") or ""),
            "cc": str(body.get("cc") or "").strip(),
            "bcc": str(body.get("bcc") or "").strip(),
            "reply_to_message_id": str(body.get("reply_to_message_id") or "").strip(),
            "thread_id": str(body.get("thread_id") or "").strip(),
        }
        if isinstance(body.get("attachments"), list):
            args["attachments"] = [str(x) for x in body["attachments"][:5] if str(x).strip()]
        payload = await _run_tool("conn_gmail_send", args)
        return JSONResponse(payload)

    async def modify_gmail(request: Request) -> Response:
        body = await _json_body(request)
        payload = await _run_tool(
            "conn_gmail_modify",
            {
                "message_id": str(body.get("message_id") or "").strip(),
                "action": str(body.get("action") or "").strip().lower(),
                "label_name": str(body.get("label_name") or "").strip(),
            },
        )
        return JSONResponse(payload)

    async def workspace_calendar(request: Request) -> Response:
        if request.method == "GET":
            cid = request.query_params.get("calendar_id", "primary").strip() or "primary"
            q = request.query_params.get("q", "").strip()
            try:
                max_results = max(1, min(25, int(request.query_params.get("max_results", "15"))))
            except ValueError:
                max_results = 15
            args: dict[str, Any] = {
                "calendar_id": cid,
                "max_results": max_results,
                "query": q,
            }
            if request.query_params.get("time_min"):
                args["time_min"] = request.query_params["time_min"]
            if request.query_params.get("time_max"):
                args["time_max"] = request.query_params["time_max"]
            return JSONResponse(await _run_tool("conn_gcal_list_events", args))

        body = await _json_body(request)
        action = str(body.get("action") or "create").strip().lower()
        if action == "create":
            args = {
                "summary": str(body.get("summary") or "").strip(),
                "start_iso": str(body.get("start_iso") or "").strip(),
                "end_iso": str(body.get("end_iso") or "").strip(),
                "description": str(body.get("description") or ""),
                "location": str(body.get("location") or "").strip(),
                "calendar_id": str(body.get("calendar_id") or "primary").strip() or "primary",
            }
            if isinstance(body.get("attendees"), list):
                args["attendees"] = [str(a) for a in body["attendees"][:20] if str(a).strip()]
            return JSONResponse(await _run_tool("conn_gcal_create_event", args))

        return JSONResponse(
            await _run_tool(
                "conn_gcal_manage",
                {
                    "action": action,
                    "event_id": str(body.get("event_id") or "").strip(),
                    "calendar_id": str(body.get("calendar_id") or "primary").strip() or "primary",
                    "summary": str(body.get("summary") or "").strip(),
                    "start_iso": str(body.get("start_iso") or "").strip(),
                    "end_iso": str(body.get("end_iso") or "").strip(),
                    "description": str(body.get("description") or ""),
                    "location": str(body.get("location") or "").strip(),
                },
            )
        )

    async def workspace_drive(request: Request) -> Response:
        if request.method == "GET":
            q = request.query_params.get("q", "").strip()
            try:
                max_results = max(1, min(50, int(request.query_params.get("max_results", "20"))))
            except ValueError:
                max_results = 20
            return JSONResponse(
                await _run_tool(
                    "conn_gdrive_files",
                    {"action": "list", "query": q, "max_results": max_results},
                )
            )

        body = await _json_body(request)
        action = str(body.get("action") or "download_text").strip().lower()
        save_path = str(body.get("save_path") or "").strip()
        if not save_path and body.get("index_to_rag") and body.get("filename"):
            safe_fn = str(body["filename"]).replace("/", "_").replace("\\", "_")
            save_path = str(mgr.settings.data_path / "downloads" / safe_fn)
        payload = await _run_tool(
            "conn_gdrive_files",
            {
                "action": action,
                "file_id": str(body.get("file_id") or "").strip(),
                "query": str(body.get("query") or "").strip(),
                "mime_export": str(body.get("mime_export") or "text/plain").strip() or "text/plain",
                "save_path": save_path,
            },
        )
        if payload.get("success") and body.get("index_to_rag") and payload.get("saved_path"):
            with contextlib.suppress(Exception):
                summary = await mgr.rag_manager.index_path(
                    str(payload["saved_path"]), recursive=False
                )
                payload["rag_indexed_chunks"] = summary.total_chunks
        return JSONResponse(payload)

    async def workspace_contacts_tasks(request: Request) -> Response:
        if request.method == "GET":
            action = request.query_params.get("action", "list_tasks").strip().lower()
            q = request.query_params.get("q", "").strip()
            tl = request.query_params.get("tasklist_id", "@default").strip() or "@default"
            return JSONResponse(
                await _run_tool(
                    "conn_google_people_tasks",
                    {"action": action, "query": q, "tasklist_id": tl},
                )
            )

        body = await _json_body(request)
        return JSONResponse(
            await _run_tool(
                "conn_google_people_tasks",
                {
                    "action": str(body.get("action") or "create_task").strip().lower(),
                    "query": str(body.get("query") or "").strip(),
                    "tasklist_id": str(body.get("tasklist_id") or "@default").strip() or "@default",
                    "task_id": str(body.get("task_id") or "").strip(),
                    "title": str(body.get("title") or "").strip(),
                    "notes": str(body.get("notes") or "").strip(),
                    "due_iso": str(body.get("due_iso") or "").strip(),
                },
            )
        )

    async def telegram_status(_request: Request) -> Response:
        return JSONResponse(mgr.telegram_gateway.get_status())

    async def telegram_config(request: Request) -> Response:
        body = await _json_body(request)
        if "bot_token" in body:
            await asyncio.to_thread(
                save_telegram_bot_token,
                mgr.settings,
                str(body.get("bot_token") or ""),
            )
        tg = mgr.settings.telegram
        if "enabled" in body:
            tg.enabled = bool(body["enabled"])
        if "forward_alerts" in body:
            tg.forward_alerts = bool(body["forward_alerts"])
        if "forward_confirmations" in body:
            tg.forward_confirmations = bool(body["forward_confirmations"])
        if "forward_assistant_replies" in body:
            tg.forward_assistant_replies = bool(body["forward_assistant_replies"])
        if body.get("unpair_all"):
            mgr.telegram_gateway.unpair_all()
        else:
            save_user_settings(mgr.settings)
        await mgr.telegram_gateway.reload()
        return JSONResponse(mgr.telegram_gateway.get_status())

    async def telegram_pair(_request: Request) -> Response:
        pairing = mgr.telegram_gateway.generate_pairing_code()
        status = mgr.telegram_gateway.get_status()
        status.update(pairing)
        return JSONResponse(status)

    return [
        Route("/api/workspace/status", workspace_status, methods=["GET"]),
        Route("/api/workspace/gmail/messages", list_gmail_messages, methods=["GET"]),
        Route("/api/workspace/gmail/message/{message_id}", read_gmail_message, methods=["GET"]),
        Route("/api/workspace/gmail/attachment", save_gmail_attachment, methods=["POST"]),
        Route("/api/workspace/gmail/drafts", list_gmail_drafts, methods=["GET"]),
        Route("/api/workspace/gmail/draft", manage_gmail_draft, methods=["POST"]),
        Route("/api/workspace/gmail/send", send_gmail, methods=["POST"]),
        Route("/api/workspace/gmail/modify", modify_gmail, methods=["POST"]),
        Route("/api/workspace/calendar", workspace_calendar, methods=["GET", "POST"]),
        Route("/api/workspace/drive", workspace_drive, methods=["GET", "POST"]),
        Route("/api/workspace/contacts_tasks", workspace_contacts_tasks, methods=["GET", "POST"]),
        Route("/api/workspace/telegram/status", telegram_status, methods=["GET"]),
        Route("/api/workspace/telegram/config", telegram_config, methods=["POST"]),
        Route("/api/workspace/telegram/pair", telegram_pair, methods=["POST"]),
    ]
