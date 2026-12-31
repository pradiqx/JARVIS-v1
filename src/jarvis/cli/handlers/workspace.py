"""Google Workspace, timers/alarms/reminders, and notes/tasks CLI handlers."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

from jarvis.cli.formatters import render_kv, render_table
from jarvis.cli.handlers._base import DispatcherMixinBase


class WorkspaceHandlersMixin(DispatcherMixinBase):
    """Handles `gmail`, `calendar`, `drive`, `tasks`, `alerts`, and `notes` groups."""

    async def _cmd_gmail(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "status":
            res = await self._client.get_workspace_status()
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GOOGLE WORKSPACE STATUS")
            )
            return
        if act == "list":
            res = await self._client.gmail_list(q=ns.q, label=ns.label, max_results=ns.limit)
            msgs = list(res.get("messages") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "From", "Subject", "Date"],
                    [[m.get("id"), m.get("from"), m.get("subject"), m.get("date")] for m in msgs],
                    title=f"GMAIL [{ns.label}] ({len(msgs)})",
                    empty_message=res.get("error") or "No messages matched.",
                ),
            )
            return
        if act == "read":
            res = await self._client.gmail_read(ns.message_id, include_thread=ns.thread)

            def _fmt_msg(d: dict[str, Any]) -> str:
                head = render_kv(
                    [
                        ("ID", d.get("id")),
                        ("From", d.get("from")),
                        ("To", d.get("to")),
                        ("Subject", d.get("subject")),
                        ("Date", d.get("date")),
                        ("Attachments", [a.get("filename") for a in (d.get("attachments") or [])]),
                    ],
                    title="GMAIL MESSAGE",
                )
                return f"{head}\n\n{d.get('body', d.get('snippet', ''))}"

            self._emit(ns, res, _fmt_msg)
            return
        if act == "drafts":
            res = await self._client.gmail_drafts(max_results=ns.limit)
            drafts = list(res.get("drafts") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Draft ID", "To", "Subject"],
                    [[dr.get("id"), dr.get("to"), dr.get("subject")] for dr in drafts],
                    title="GMAIL DRAFTS",
                ),
            )
            return
        if act in {"draft-create", "send"}:
            body_text = ns.body
            if getattr(ns, "body_file", ""):
                body_path = Path(ns.body_file)
                body_text = await asyncio.to_thread(body_path.read_text, encoding="utf-8")
            payload = {
                "to": ns.to,
                "subject": ns.subject,
                "body": body_text,
                "cc": ns.cc,
                "bcc": ns.bcc,
            }
            if act == "draft-create":
                payload["action"] = "create"
                res = await self._client.gmail_draft_manage(payload)
            else:
                res = await self._client.gmail_send(payload)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"GMAIL {act.upper()}"))
            return
        if act in {"draft-send", "draft-delete"}:
            sub = "send" if act == "draft-send" else "delete"
            res = await self._client.gmail_draft_manage({"action": sub, "draft_id": ns.draft_id})
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title=f"GMAIL DRAFT {sub.upper()}")
            )
            return
        if act == "attachment":
            res = await self._client.gmail_save_attachment(
                ns.message_id,
                ns.attachment_name,
                save_path=ns.save_path,
                index_to_rag=ns.rag,
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GMAIL ATTACHMENT"))
            return
        if act == "modify":
            res = await self._client.gmail_modify(ns.message_id, ns.action, ns.label_name)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GMAIL MODIFY"))

    async def _cmd_calendar(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.calendar_list(q=ns.q, max_results=ns.limit)
            events = list(res.get("events") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Start", "End", "Summary", "Location"],
                    [
                        [
                            e.get("id"),
                            e.get("start"),
                            e.get("end"),
                            e.get("summary"),
                            e.get("location"),
                        ]
                        for e in events
                    ],
                    title="GOOGLE CALENDAR EVENTS",
                    empty_message=res.get("error") or "No events found.",
                ),
            )
            return
        if act == "create":
            res = await self._client.calendar_action(
                {
                    "action": "create",
                    "summary": ns.summary,
                    "start_iso": ns.start_iso,
                    "end_iso": ns.end_iso,
                    "description": ns.description,
                    "location": ns.location,
                }
            )
        elif act == "delete":
            res = await self._client.calendar_action({"action": "delete", "event_id": ns.event_id})
        else:
            res = await self._client.calendar_action(
                {"action": "rsvp", "event_id": ns.event_id, "rsvp": ns.response}
            )
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"CALENDAR {act.upper()}"))

    async def _cmd_drive(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act in {"list", "search"}:
            q = " ".join(ns.query) if act == "search" else ns.q
            max_res = 20 if act == "search" else ns.limit
            res = await self._client.drive_list(q=q, max_results=max_res)
            files = list(res.get("files") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Name", "MIME Type", "Modified"],
                    [
                        [f.get("id"), f.get("name"), f.get("mimeType"), f.get("modifiedTime")]
                        for f in files
                    ],
                    title="GOOGLE DRIVE FILES",
                    empty_message=res.get("error") or "No Drive files found.",
                ),
            )
            return
        res = await self._client.drive_action(
            {
                "action": "download_file" if ns.save_path else "download_text",
                "file_id": ns.file_id,
                "save_path": ns.save_path,
                "index_to_rag": ns.rag,
            }
        )
        self._emit(
            ns,
            res,
            lambda d: d.get("content") or render_kv(list(d.items()), title="DRIVE FILE"),
        )

    async def _cmd_tasks(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.contacts_tasks_list(action="list_tasks", q=ns.q)
            items = list(res.get("tasks") or res.get("items") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Status", "Title", "Due"],
                    [[t.get("id"), t.get("status"), t.get("title"), t.get("due")] for t in items],
                    title="GOOGLE TASKS",
                    empty_message=res.get("error") or "No tasks found.",
                ),
            )
            return
        if act == "contacts":
            q = ns.q
            res = await self._client.contacts_tasks_list(
                action="search_contacts" if q else "list_contacts", q=q
            )
            contacts = list(res.get("contacts") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Name", "Email", "Phone"],
                    [[c.get("name"), c.get("email"), c.get("phone")] for c in contacts],
                    title="GOOGLE CONTACTS",
                    empty_message=res.get("error") or "No contacts found.",
                ),
            )
            return
        if act == "create":
            res = await self._client.contacts_tasks_action(
                {
                    "action": "create_task",
                    "title": " ".join(ns.title),
                    "notes": ns.notes,
                    "due_iso": ns.due_iso,
                }
            )
        elif act == "complete":
            res = await self._client.contacts_tasks_action(
                {"action": "complete_task", "task_id": ns.task_id}
            )
        else:
            res = await self._client.contacts_tasks_action(
                {"action": "delete_task", "task_id": ns.task_id}
            )
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"TASKS {act.upper()}"))

    async def _cmd_alerts(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_productivity()
            alerts = list(res.get("alerts") or [])
            self._emit(
                ns,
                {"alerts": alerts},
                lambda _d: render_table(
                    ["ID", "Kind", "Status", "Title", "Trigger At"],
                    [
                        [
                            a.get("id"),
                            a.get("kind"),
                            a.get("status"),
                            a.get("title"),
                            a.get("trigger_at_local"),
                        ]
                        for a in alerts
                    ],
                    title="TIMERS / ALARMS / REMINDERS",
                ),
            )
            return
        if act == "timer":
            res = await self._client.create_alert(
                {"kind": "timer", "seconds": ns.seconds, "title": " ".join(ns.title) or "Timer"}
            )
            self._emit(
                ns,
                res,
                lambda d: render_kv(list((d.get("alert") or d).items()), title="TIMER CREATED"),
            )
            return
        if act in {"alarm", "reminder"}:
            res = await self._client.create_alert(
                {"kind": act, "time_str": ns.time_str, "title": " ".join(ns.title) or act.title()}
            )
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    list((d.get("alert") or d).items()), title=f"{act.upper()} CREATED"
                ),
            )
            return
        if act == "dismiss":
            if ns.alert_id is not None:
                res = await self._client.update_alert(ns.alert_id, "dismiss")
            else:
                items = list((await self._client.get_productivity()).get("alerts") or [])
                fired = [a for a in items if a.get("status") == "fired"]
                count = 0
                for a in fired:
                    await self._client.update_alert(int(a["id"]), "dismiss")
                    count += 1
                res = {"dismissed_count": count}
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ALERT DISMISSED"))
            return
        res = await self._client.update_alert(ns.alert_id, "cancel")
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ALERT CANCELLED"))

    async def _cmd_notes(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_productivity()
            items = list(res.get("notes_tasks") or [])
            self._emit(
                ns,
                {"notes_tasks": items},
                lambda _d: render_table(
                    ["ID", "Done", "Kind", "Content"],
                    [
                        [n.get("id"), n.get("completed"), n.get("kind"), n.get("content")]
                        for n in items
                    ],
                    title="NOTES & TASKS",
                ),
            )
            return
        if act == "add":
            res = await self._client.create_note_task(ns.kind, " ".join(ns.content))
            self._emit(
                ns,
                res,
                lambda d: render_kv(list((d.get("item") or d).items()), title="NOTE/TASK ADDED"),
            )
            return
        if act == "done":
            res = await self._client.complete_note_task(ns.item_id)
            self._emit(ns, res, lambda d: f"Task #{d.get('id')} completed={d.get('completed')}")
            return
        res = await self._client.delete_note_task(ns.item_id)
        self._emit(ns, res, lambda d: f"Item #{d.get('id')} deleted={d.get('deleted')}")

    async def _cmd_telegram(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "status":
            res = await self._client.telegram_status()
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="TELEGRAM GATEWAY STATUS")
            )
            return
        if act == "pair":
            res = await self._client.telegram_pair()
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [
                        ("Pairing Code", d.get("code") or d.get("pairing_code")),
                        ("Expires In (s)", d.get("expires_in_seconds")),
                        ("Bot Username", d.get("bot_username") or "(unset)"),
                    ],
                    title="TELEGRAM PAIRING CODE",
                ),
            )
            return
        if act in {"enable", "disable", "unpair"}:
            payload: dict[str, Any] = (
                {"unpair_all": True} if act == "unpair" else {"enabled": (act == "enable")}
            )
            res = await self._client.telegram_config(payload)
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title=f"TELEGRAM {act.upper()}")
            )
            return
        if act == "set-token":
            res = await self._client.telegram_config({"bot_token": str(ns.token)})
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="TELEGRAM TOKEN UPDATED")
            )
