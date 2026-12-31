"""Google Calendar, Contacts, Tasks, and Drive connector tools."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from jarvis.connectors.adapters._common import (
    _SAFE_CAL_ID_RE,
    _SAFE_GOOGLE_ID_RE,
    _clean_external,
    _google_request,
    _validate_download_filename_and_path,
    format_google_api_error,
    resolve_http_factory,
    write_bytes_async,
)
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.core.errors import classify_error
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult


class GCalListEventsArgs(BaseModel):
    calendar_id: str = Field(default="primary")
    max_results: int = Field(default=10, ge=1, le=25)
    query: str = Field(default="", description="Optional text filter query.")
    time_min: str | None = Field(
        default=None, description="RFC3339 lower bound timestamp (defaults to now UTC)."
    )
    time_max: str | None = Field(
        default=None, description="Optional RFC3339 upper bound timestamp."
    )


class GCalListEventsTool(BaseTool):
    name = "conn_gcal_list_events"
    description = "List upcoming Google Calendar events (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = GCalListEventsArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: GCalListEventsArgs) -> ToolResult:
        cid = args.calendar_id.strip()
        if not _SAFE_CAL_ID_RE.match(cid):
            return ToolResult(success=False, error="Invalid Google Calendar ID.")
        time_min = (args.time_min or datetime.now(UTC).isoformat()).strip()
        params: dict[str, Any] = {
            "maxResults": args.max_results,
            "singleEvents": "true",
            "orderBy": "startTime",
            "timeMin": time_min,
        }
        if args.time_max:
            params["timeMax"] = args.time_max.strip()
        if args.query.strip():
            params["q"] = args.query.strip()
        try:
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    f"https://www.googleapis.com/calendar/v3/calendars/{cid}/events",
                    params=params,
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=format_google_api_error("Google Calendar", resp)
                )
            events = []
            for ev in (resp.json().get("items") or [])[: args.max_results]:
                start = ev.get("start") or {}
                end = ev.get("end") or {}
                events.append(
                    {
                        "id": str(ev.get("id", "")),
                        "summary": _clean_external(str(ev.get("summary", "")), max_len=240),
                        "start": str(start.get("dateTime") or start.get("date") or ""),
                        "end": str(end.get("dateTime") or end.get("date") or ""),
                        "location": _clean_external(str(ev.get("location", "")), max_len=160),
                        "description": _clean_external(str(ev.get("description", "")), max_len=400),
                        "htmlLink": _clean_external(str(ev.get("htmlLink", "")), max_len=300),
                    }
                )
            return ToolResult(
                success=True, data={"calendar_id": cid, "count": len(events), "events": events}
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                error=classify_error(exc, service="Google Workspace").format_with_hint(),
            )


class GCalCreateEventArgs(BaseModel):
    summary: str = Field(..., min_length=1, max_length=240)
    start_iso: str = Field(
        ..., description="RFC3339 start datetime (e.g. '2026-12-25T10:00:00+05:30')."
    )
    end_iso: str = Field(..., description="RFC3339 end datetime.")
    description: str = Field(default="", max_length=2000)
    location: str = Field(default="", max_length=240)
    attendees: list[str] = Field(default_factory=list, max_length=20)
    calendar_id: str = Field(default="primary")


class GCalCreateEventTool(BaseTool):
    name = "conn_gcal_create_event"
    description = "Create a Google Calendar event (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = GCalCreateEventArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: GCalCreateEventArgs) -> ToolResult:
        cid = args.calendar_id.strip()
        if not _SAFE_CAL_ID_RE.match(cid):
            return ToolResult(success=False, error="Invalid Google Calendar ID.")
        payload: dict[str, Any] = {
            "summary": args.summary.strip(),
            "description": args.description,
            "start": {"dateTime": args.start_iso.strip()},
            "end": {"dateTime": args.end_iso.strip()},
        }
        if args.location.strip():
            payload["location"] = args.location.strip()
        if args.attendees:
            payload["attendees"] = [
                {"email": a.strip()} for a in args.attendees if a.strip() and "\n" not in a
            ]
        try:
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "POST",
                    f"https://www.googleapis.com/calendar/v3/calendars/{cid}/events",
                    json_body=payload,
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=format_google_api_error("Google Calendar", resp)
                )
            created = resp.json()
            return ToolResult(
                success=True,
                data={
                    "id": str(created.get("id", "")),
                    "summary": _clean_external(str(created.get("summary", "")), max_len=240),
                    "htmlLink": _clean_external(str(created.get("htmlLink", "")), max_len=300),
                },
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                error=classify_error(exc, service="Google Workspace").format_with_hint(),
            )


class GCalManageArgs(BaseModel):
    action: Literal["get", "update", "delete", "list_calendars"] = "get"
    event_id: str = Field(default="", max_length=200)
    calendar_id: str = Field(default="primary")
    summary: str = Field(default="", max_length=240)
    start_iso: str = Field(default="", max_length=80)
    end_iso: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=2000)
    location: str = Field(default="", max_length=240)


class GCalManageTool(BaseTool):
    name = "conn_gcal_manage"
    description = (
        "Inspect calendars or get event (`Tier 1 SAFE`), update event (`Tier 2 CONFIRM`), "
        "or delete event (`Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GCalManageArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()

    def effective_risk_tier(self, args: GCalManageArgs) -> RiskTier:
        if args.action == "delete":
            return RiskTier.RESTRICTED
        if args.action == "update":
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GCalManageArgs) -> str | None:
        if not _SAFE_CAL_ID_RE.match(args.calendar_id.strip()):
            return "Invalid Google Calendar ID."
        if args.action != "list_calendars" and not args.event_id.strip():
            return f"'event_id' is required for action '{args.action}'."
        if args.event_id.strip() and not _SAFE_GOOGLE_ID_RE.match(args.event_id.strip()):
            return "Invalid Google Calendar event ID."
        return None

    async def execute(self, args: GCalManageArgs) -> ToolResult:
        cid = args.calendar_id.strip()
        eid = args.event_id.strip()
        try:
            async with self._http_factory() as client:
                if args.action == "list_calendars":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        "https://www.googleapis.com/calendar/v3/users/me/calendarList",
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Google Calendar", resp),
                        )
                    cals = [
                        {
                            "id": str(c.get("id", "")),
                            "summary": _clean_external(str(c.get("summary", "")), max_len=200),
                            "primary": bool(c.get("primary", False)),
                        }
                        for c in (resp.json().get("items") or [])[:25]
                    ]
                    return ToolResult(success=True, data={"count": len(cals), "calendars": cals})

                ev_url = f"https://www.googleapis.com/calendar/v3/calendars/{cid}/events/{eid}"
                if args.action == "get":
                    resp = await _google_request(self._oauth, client, "GET", ev_url)
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Google Calendar", resp),
                        )
                    ev = resp.json()
                    return ToolResult(
                        success=True,
                        data={
                            "id": str(ev.get("id", "")),
                            "summary": _clean_external(str(ev.get("summary", "")), max_len=240),
                            "start": str((ev.get("start") or {}).get("dateTime") or ""),
                            "end": str((ev.get("end") or {}).get("dateTime") or ""),
                            "location": _clean_external(str(ev.get("location", "")), max_len=160),
                            "description": _clean_external(
                                str(ev.get("description", "")), max_len=1000
                            ),
                        },
                    )
                if args.action == "update":
                    patch: dict[str, Any] = {}
                    if args.summary.strip():
                        patch["summary"] = args.summary.strip()
                    if args.description:
                        patch["description"] = args.description
                    if args.location.strip():
                        patch["location"] = args.location.strip()
                    if args.start_iso.strip():
                        patch["start"] = {"dateTime": args.start_iso.strip()}
                    if args.end_iso.strip():
                        patch["end"] = {"dateTime": args.end_iso.strip()}
                    resp = await _google_request(
                        self._oauth, client, "PATCH", ev_url, json_body=patch
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Google Calendar", resp),
                        )
                    return ToolResult(success=True, data={"id": eid, "updated": True})

                resp = await _google_request(self._oauth, client, "DELETE", ev_url)
                if resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=format_google_api_error("Google Calendar", resp)
                    )
                return ToolResult(success=True, data={"id": eid, "deleted": True})
        except Exception as exc:
            return ToolResult(
                success=False,
                error=classify_error(exc, service="Google Workspace").format_with_hint(),
            )


class GooglePeopleTasksArgs(BaseModel):
    action: Literal[
        "search_contacts",
        "list_tasklists",
        "list_tasks",
        "create_task",
        "complete_task",
        "delete_task",
    ] = "search_contacts"
    query: str = Field(default="", max_length=160)
    tasklist_id: str = Field(default="@default", max_length=120)
    task_id: str = Field(default="", max_length=160)
    title: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=1000)
    due_iso: str = Field(default="", max_length=60)
    max_results: int = Field(default=15, ge=1, le=50)


class GooglePeopleTasksTool(BaseTool):
    name = "conn_google_people_tasks"
    description = (
        "Search Google Contacts or list Google Tasks (`Tier 1 SAFE`), create/complete tasks "
        "(`Tier 2 CONFIRM`), or delete a task (`Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GooglePeopleTasksArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()

    def effective_risk_tier(self, args: GooglePeopleTasksArgs) -> RiskTier:
        if args.action == "delete_task":
            return RiskTier.RESTRICTED
        if args.action in {"create_task", "complete_task"}:
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GooglePeopleTasksArgs) -> str | None:
        if not _SAFE_GOOGLE_ID_RE.match(args.tasklist_id.strip() or "@default"):
            return "Invalid Google Tasks list ID."
        if args.action in {"complete_task", "delete_task"} and not args.task_id.strip():
            return f"'task_id' is required for '{args.action}'."
        if args.action == "create_task" and not args.title.strip():
            return "'title' is required for 'create_task'."
        return None

    async def execute(self, args: GooglePeopleTasksArgs) -> ToolResult:
        try:
            async with self._http_factory() as client:
                if args.action == "search_contacts":
                    if args.query.strip():
                        resp = await _google_request(
                            self._oauth,
                            client,
                            "GET",
                            "https://people.googleapis.com/v1/people:searchContacts",
                            params={
                                "query": args.query.strip(),
                                "readMask": "names,emailAddresses,phoneNumbers",
                                "pageSize": args.max_results,
                            },
                        )
                        raw_rows = (
                            [
                                (r.get("person") or {})
                                for r in (resp.json().get("results") or [])
                            ]
                            if resp.status_code < 400
                            else []
                        )
                    else:
                        resp = await _google_request(
                            self._oauth,
                            client,
                            "GET",
                            "https://people.googleapis.com/v1/people/me/connections",
                            params={
                                "personFields": "names,emailAddresses,phoneNumbers",
                                "pageSize": args.max_results,
                            },
                        )
                        raw_rows = (
                            resp.json().get("connections") or [] if resp.status_code < 400 else []
                        )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=format_google_api_error("Google Contacts", resp),
                        )
                    contacts = []
                    for p in raw_rows[: args.max_results]:
                        names = p.get("names") or []
                        emails = p.get("emailAddresses") or []
                        phones = p.get("phoneNumbers") or []
                        contacts.append(
                            {
                                "name": _clean_external(
                                    str((names[0] if names else {}).get("displayName", "")),
                                    max_len=120,
                                ),
                                "email": _clean_external(
                                    str((emails[0] if emails else {}).get("value", "")),
                                    max_len=160,
                                ),
                                "phone": _clean_external(
                                    str((phones[0] if phones else {}).get("value", "")),
                                    max_len=40,
                                ),
                            }
                        )
                    return ToolResult(
                        success=True, data={"count": len(contacts), "contacts": contacts}
                    )

                if args.action == "list_tasklists":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        "https://tasks.googleapis.com/tasks/v1/users/@me/lists",
                        params={"maxResults": args.max_results},
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=format_google_api_error("Google Tasks", resp)
                        )
                    lists = [
                        {
                            "id": str(t.get("id", "")),
                            "title": _clean_external(str(t.get("title", "")), max_len=160),
                        }
                        for t in (resp.json().get("items") or [])
                    ]
                    return ToolResult(success=True, data={"count": len(lists), "tasklists": lists})

                tl = args.tasklist_id.strip() or "@default"
                tasks_base = f"https://tasks.googleapis.com/tasks/v1/lists/{tl}/tasks"
                if args.action == "list_tasks":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        tasks_base,
                        params={"maxResults": args.max_results},
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=format_google_api_error("Google Tasks", resp)
                        )
                    tasks = [
                        {
                            "id": str(t.get("id", "")),
                            "title": _clean_external(str(t.get("title", "")), max_len=240),
                            "status": str(t.get("status", "needsAction")),
                            "due": str(t.get("due", "")),
                            "notes": _clean_external(str(t.get("notes", "")), max_len=300),
                        }
                        for t in (resp.json().get("items") or [])[: args.max_results]
                    ]
                    return ToolResult(success=True, data={"count": len(tasks), "tasks": tasks})

                if args.action == "create_task":
                    payload: dict[str, Any] = {"title": args.title.strip()}
                    if args.notes.strip():
                        payload["notes"] = args.notes.strip()
                    if args.due_iso.strip():
                        payload["due"] = args.due_iso.strip()
                    resp = await _google_request(
                        self._oauth, client, "POST", tasks_base, json_body=payload
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=format_google_api_error("Google Tasks", resp)
                        )
                    created = resp.json()
                    return ToolResult(
                        success=True,
                        data={
                            "id": str(created.get("id", "")),
                            "title": _clean_external(str(created.get("title", "")), max_len=240),
                            "created": True,
                        },
                    )

                tid = args.task_id.strip()
                if args.action == "complete_task":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "PATCH",
                        f"{tasks_base}/{tid}",
                        json_body={"status": "completed"},
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=format_google_api_error("Google Tasks", resp)
                        )
                    return ToolResult(success=True, data={"id": tid, "completed": True})

                resp = await _google_request(self._oauth, client, "DELETE", f"{tasks_base}/{tid}")
                if resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=format_google_api_error("Google Tasks", resp)
                    )
                return ToolResult(success=True, data={"id": tid, "deleted": True})
        except Exception as exc:
            return ToolResult(
                success=False,
                error=classify_error(exc, service="Google Workspace").format_with_hint(),
            )


class GoogleDriveFilesArgs(BaseModel):
    action: Literal["list", "get_metadata", "download_text"] = "list"
    query: str = Field(default="", max_length=200)
    file_id: str = Field(default="", max_length=200)
    mime_export: str = Field(default="text/plain", max_length=120)
    save_path: str = Field(
        default="",
        description="Optional destination path inside an allowed folder when downloading text.",
    )
    max_results: int = Field(default=15, ge=1, le=50)


class GoogleDriveFilesTool(BaseTool):
    name = "conn_gdrive_files"
    description = (
        "Search/inspect Google Drive files or read bounded text (`Tier 1 SAFE`), or download "
        "a safe file to an allowed folder (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GoogleDriveFilesArgs
    path_arg_names = ("save_path",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or resolve_http_factory()

    def effective_risk_tier(self, args: GoogleDriveFilesArgs) -> RiskTier:
        if args.save_path.strip():
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GoogleDriveFilesArgs) -> str | None:
        if args.action != "list" and not args.file_id.strip():
            return f"'file_id' is required for action '{args.action}'."
        if args.file_id.strip() and not _SAFE_GOOGLE_ID_RE.match(args.file_id.strip()):
            return "Invalid Google Drive file ID."
        return _validate_download_filename_and_path("", args.save_path)

    async def execute(self, args: GoogleDriveFilesArgs) -> ToolResult:
        try:
            async with self._http_factory() as client:
                if args.action == "list":
                    q_clauses = ["trashed = false"]
                    if args.query.strip():
                        safe_q = args.query.strip().replace("'", "\\'")
                        q_clauses.append(f"name contains '{safe_q}'")
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        "https://www.googleapis.com/drive/v3/files",
                        params={
                            "q": " and ".join(q_clauses),
                            "pageSize": args.max_results,
                            "fields": "files(id,name,mimeType,size,modifiedTime,webViewLink)",
                        },
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=format_google_api_error("Google Drive", resp)
                        )
                    files = [
                        {
                            "id": str(f.get("id", "")),
                            "name": _clean_external(str(f.get("name", "")), max_len=180),
                            "mime_type": str(f.get("mimeType", "")),
                            "size": str(f.get("size", "")),
                            "modified_time": str(f.get("modifiedTime", "")),
                            "web_view_link": _clean_external(
                                str(f.get("webViewLink", "")), max_len=300
                            ),
                        }
                        for f in (resp.json().get("files") or [])[: args.max_results]
                    ]
                    return ToolResult(success=True, data={"count": len(files), "files": files})

                fid = args.file_id.strip()
                meta_resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    f"https://www.googleapis.com/drive/v3/files/{fid}",
                    params={"fields": "id,name,mimeType,size,modifiedTime,webViewLink"},
                )
                if meta_resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=format_google_api_error("Google Drive", meta_resp)
                    )
                meta = meta_resp.json()
                fname = str(meta.get("name", "drive_file"))
                mime = str(meta.get("mimeType", ""))
                if args.action == "get_metadata":
                    return ToolResult(
                        success=True,
                        data={
                            "id": fid,
                            "name": _clean_external(fname, max_len=180),
                            "mime_type": mime,
                            "size": str(meta.get("size", "")),
                            "modified_time": str(meta.get("modifiedTime", "")),
                            "web_view_link": _clean_external(
                                str(meta.get("webViewLink", "")), max_len=300
                            ),
                        },
                    )

                if err := _validate_download_filename_and_path(fname, args.save_path):
                    return ToolResult(success=False, error=err)

                is_gdoc = mime.startswith("application/vnd.google-apps.")
                if is_gdoc:
                    dl_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://www.googleapis.com/drive/v3/files/{fid}/export",
                        params={"mimeType": args.mime_export.strip() or "text/plain"},
                    )
                else:
                    dl_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://www.googleapis.com/drive/v3/files/{fid}",
                        params={"alt": "media"},
                    )
                if dl_resp.status_code >= 400:
                    return ToolResult(
                        success=False,
                        error=format_google_api_error("Google Drive Download", dl_resp),
                    )
                raw = dl_resp.content
                saved_path = ""
                if args.save_path.strip():
                    out_p = await write_bytes_async(args.save_path.strip(), raw)
                    saved_path = str(out_p)
                text_preview = ""
                if (
                    mime.startswith("text/")
                    or "json" in mime
                    or is_gdoc
                    or args.mime_export.startswith("text/")
                ):
                    text_preview = _clean_external(
                        raw.decode("utf-8", errors="replace"), max_len=8000
                    )
                return ToolResult(
                    success=True,
                    data={
                        "id": fid,
                        "name": _clean_external(fname, max_len=180),
                        "mime_type": mime,
                        "bytes": len(raw),
                        "saved_path": saved_path,
                        "content": text_preview,
                    },
                )
        except Exception as exc:
            return ToolResult(
                success=False,
                error=classify_error(exc, service="Google Workspace").format_with_hint(),
            )
