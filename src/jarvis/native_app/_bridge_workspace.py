"""Workspace (Gmail, Calendar, Drive, Contacts, Notes & Alerts) slots for NativeBridge."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6 import QtCore, QtWidgets

from jarvis.config.settings import save_user_settings
from jarvis.connectors.telegram_gateway import save_telegram_bot_token
from jarvis.native_app._collectors import format_bytes, format_email_rows

if TYPE_CHECKING:
    from jarvis.brain.session_manager import SessionManager


class _BridgeWorkspaceMixin:
    """Tab 3 (Google Workspace, Reminders & Notes) QML slots."""

    @QtCore.Slot()
    def refreshWorkspaceStatus(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        st = mgr.connector_manager.oauth_manager.get_auth_status()
        self._google_oauth_connected = bool(st.get("oauth_connected", False))
        self._google_app_pw_configured = bool(st.get("has_app_password", False))
        self._google_client_id_configured = bool(st.get("has_client_id", False))
        self._gmail_address = str(st.get("gmail_address") or "")
        self._workspace_auth_method = str(st.get("auth_method") or "none")
        self._workspace_can_write = bool(st.get("can_write_calendar_tasks", False))
        if self._google_oauth_connected:
            self._workspace_summary_text = (
                f"Signed in with Google OAuth ({self._gmail_address or 'account ready'})"
            )
        elif self._google_app_pw_configured:
            self._workspace_summary_text = f"Connected to Gmail IMAP/SMTP ({self._gmail_address})"
        else:
            self._workspace_summary_text = "Google Workspace is not connected yet."
        self.workspaceChanged.emit()
        self.loadProductivity()
        self._apply_telegram_status(mgr.telegram_gateway.get_status())

    def _apply_telegram_status(self: Any, st: dict[str, Any]) -> None:
        self._telegram_enabled = bool(st.get("enabled", False))
        self._telegram_running = bool(st.get("running", False))
        self._telegram_has_token = bool(st.get("has_token", False))
        self._telegram_bot_username = str(st.get("bot_username") or "")
        self._telegram_paired_count = int(st.get("paired_count", 0))
        self._telegram_pairing_code = str(st.get("pairing_code") or "")
        self._telegram_forward_alerts = bool(st.get("forward_alerts", True))
        self._telegram_forward_confirmations = bool(st.get("forward_confirmations", True))
        self._telegram_forward_replies = bool(st.get("forward_assistant_replies", True))
        self.workspaceChanged.emit()

    @QtCore.Slot()
    def refreshTelegramStatus(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        self._apply_telegram_status(mgr.telegram_gateway.get_status())

    @QtCore.Slot(str, bool, bool, bool, bool)
    def saveTelegramConfig(
        self: Any,
        bot_token: str,
        enabled: bool,
        forward_alerts: bool,
        forward_confirmations: bool,
        forward_replies: bool,
    ) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            clean_tok = bot_token.strip()
            if clean_tok:
                save_telegram_bot_token(mgr.settings, clean_tok)
            tg = mgr.settings.telegram
            tg.enabled = bool(enabled)
            tg.forward_alerts = bool(forward_alerts)
            tg.forward_confirmations = bool(forward_confirmations)
            tg.forward_assistant_replies = bool(forward_replies)
            save_user_settings(mgr.settings)
            await mgr.telegram_gateway.reload()
            return mgr.telegram_gateway.get_status()

        def _ok(st: dict[str, Any]) -> None:
            self._apply_telegram_status(st)
            self._set_banner("Telegram gateway settings saved.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Telegram update failed")

    @QtCore.Slot()
    def startTelegramPairing(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        mgr.telegram_gateway.generate_pairing_code()
        st = mgr.telegram_gateway.get_status()
        self._apply_telegram_status(st)
        code = str(st.get("pairing_code") or "")
        self._set_banner(
            f"Pairing code {code} ready (send `/pair {code}` in Telegram).",
            "info",
        )

    @QtCore.Slot()
    def unpairTelegramAll(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        cleared = mgr.telegram_gateway.unpair_all()
        self._apply_telegram_status(mgr.telegram_gateway.get_status())
        self._set_banner(f"Removed {cleared} paired Telegram device(s).", "info")

    @QtCore.Slot(str, str)
    def saveGmailAppPassword(self: Any, email_addr: str, app_password: str) -> None:
        addr = email_addr.strip()
        pw = app_password.strip()
        if not addr or not pw:
            self._set_banner("Enter both your Gmail address and App Password.", "warn")
            return

        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.configure_gallery_secrets(
                "google_workspace",
                {"GMAIL_ADDRESS": addr, "GMAIL_APP_PASSWORD": pw},
                enable=True,
            )

        def _ok(_res: Any) -> None:
            self.refreshWorkspaceStatus()
            self.refreshExtensions()
            self._set_banner(f"Saved Gmail App Password cleanly for {addr}.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Gmail setup failed")

    @QtCore.Slot(str, str)
    def saveGoogleOAuthClient(self: Any, client_id: str, client_secret: str) -> None:
        cid = client_id.strip()
        sec = client_secret.strip()
        if not cid:
            self._set_banner("Enter your Google OAuth Client ID.", "warn")
            return
        updates = {"GOOGLE_OAUTH_CLIENT_ID": cid}
        if sec:
            updates["GOOGLE_OAUTH_CLIENT_SECRET"] = sec

        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.configure_gallery_secrets(
                "google_workspace", updates, enable=True
            )

        def _ok(_res: Any) -> None:
            self.refreshWorkspaceStatus()
            self._set_banner("Saved Google OAuth Client credentials.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="OAuth credential save failed")

    @QtCore.Slot()
    def startGoogleSignIn(self: Any) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await mgr.connector_manager.start_google_oauth()

        def _ok(_res: dict[str, Any]) -> None:
            self.refreshWorkspaceStatus()
            self.refreshExtensions()
            self._set_banner("Signed in to Google Workspace via OAuth2.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Google OAuth sign-in failed")

    @QtCore.Slot()
    def disconnectGoogleAccount(self: Any) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.connector_manager.disconnect_google_workspace()

        def _ok(_res: Any) -> None:
            self._gmail_messages_model.set_items([])
            self._gmail_drafts_model.set_items([])
            self._calendar_events_model.set_items([])
            self._drive_files_model.set_items([])
            self._selected_email_id = ""
            self._selected_email_subject = ""
            self._selected_email_body = ""
            self.refreshWorkspaceStatus()
            self._set_banner("Google Workspace disconnected.", "info")

        self._run_bg(_op, on_success=_ok, error_prefix="Disconnect failed")

    @QtCore.Slot(str, str)
    def loadGmailInbox(self: Any, label: str, query: str) -> None:
        lbl = label.strip().upper() or "INBOX"
        q = query.strip()
        self._last_mail_label = lbl
        self._last_mail_query = q

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr,
                "conn_gmail_list",
                {"label": lbl, "query": q, "max_results": 20},
            )

        def _ok(res: dict[str, Any]) -> None:
            if not res.get("success", False):
                self._set_banner(str(res.get("error") or "Could not load emails."), "warn")
                return
            msgs = res.get("messages") or []
            self._gmail_messages_model.set_items(format_email_rows(msgs))
            self._set_banner(f"Loaded {len(msgs)} message(s) from {lbl}.", "info")

        self._run_bg(_op, on_success=_ok, error_prefix="Gmail list failed")

    @QtCore.Slot(str)
    def openEmailMessage(self: Any, message_id: str) -> None:
        mid = message_id.strip()
        if not mid:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "conn_gmail_read", {"message_id": mid, "include_thread": False}
            )

        def _ok(res: dict[str, Any]) -> None:
            if not res.get("success", False):
                self._set_banner(str(res.get("error") or "Could not open message."), "warn")
                return
            self._selected_email_id = str(res.get("id") or mid)
            self._selected_email_subject = str(res.get("subject") or "(No subject)")
            self._selected_email_from = str(res.get("from") or "")
            self._selected_email_to = str(res.get("to") or "")
            self._selected_email_date = str(res.get("date") or "")
            self._selected_email_body = str(res.get("body") or res.get("snippet") or "")
            self._selected_email_unread = bool(res.get("unread", False))
            self._selected_email_starred = bool(res.get("starred", False))
            atts = [
                {
                    "filename": str(a.get("filename") or "attachment.bin"),
                    "mimeType": str(a.get("mime_type") or ""),
                    "sizeBytes": int(a.get("size_bytes") or 0),
                    "sizeDisplay": format_bytes(int(a.get("size_bytes") or 0)),
                    "attachmentId": str(a.get("attachment_id") or ""),
                }
                for a in (res.get("attachments") or [])
            ]
            self._gmail_attachments_model.set_items(atts)
            self.workspaceChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Read email failed")

    @QtCore.Slot(str, bool)
    def saveEmailAttachment(self: Any, attachment_name: str, index_to_rag: bool) -> None:
        if not self._selected_email_id or not attachment_name.strip():
            return
        fname = Path(attachment_name.strip()).name
        if index_to_rag:
            dest = str((self._settings.data_path / "rag_inbox" / fname).resolve())
        else:
            if QtWidgets.QApplication.instance() is None:
                return
            chosen, _ = QtWidgets.QFileDialog.getSaveFileName(
                None, "Save Attachment", str(Path.home() / "Downloads" / fname)
            )
            if not chosen:
                return
            dest = chosen

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            res = await self._run_tool_on_loop(
                mgr,
                "conn_gmail_read",
                {
                    "message_id": self._selected_email_id,
                    "save_attachment_name": fname,
                    "save_path": dest,
                },
            )
            if res.get("success") and index_to_rag:
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                await mgr.rag_manager.index_path(dest)
            return res

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner(f"Saved attachment {fname}.", "success")
                if index_to_rag:
                    self._refresh_rag_only()
            else:
                self._set_banner(str(res.get("error") or "Attachment download cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Attachment download failed")

    @QtCore.Slot(str, str)
    def modifyEmail(self: Any, message_id: str, action: str) -> None:
        mid = message_id.strip() or self._selected_email_id
        if not mid:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "conn_gmail_modify", {"message_id": mid, "action": action}
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                if mid == self._selected_email_id:
                    if action == "mark_read":
                        self._selected_email_unread = False
                    elif action == "mark_unread":
                        self._selected_email_unread = True
                    elif action == "star":
                        self._selected_email_starred = True
                    elif action == "unstar":
                        self._selected_email_starred = False
                    self.workspaceChanged.emit()
                self._set_banner(f"Updated email ({action.replace('_', ' ')}).", "success")
                self.loadGmailInbox(self._last_mail_label, self._last_mail_query)
            else:
                self._set_banner(str(res.get("error") or "Email update cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Email update failed")

    @QtCore.Slot(str, str, str, str, str)
    def sendOrDraftEmail(
        self: Any, mode: str, to_addr: str, subject: str, body: str, cc_addr: str
    ) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            if mode == "draft":
                return await self._run_tool_on_loop(
                    mgr,
                    "conn_gmail_draft",
                    {
                        "action": "create",
                        "to": to_addr.strip(),
                        "subject": subject.strip(),
                        "body": body,
                        "cc": cc_addr.strip(),
                    },
                )
            return await self._run_tool_on_loop(
                mgr,
                "conn_gmail_send",
                {
                    "to": to_addr.strip(),
                    "subject": subject.strip(),
                    "body": body,
                    "cc": cc_addr.strip(),
                },
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                msg = "Saved draft to Gmail." if mode == "draft" else "Email sent cleanly."
                self._set_banner(msg, "success")
                if mode != "draft":
                    self.formCleared.emit("compose_email")
                self.loadGmailDrafts()
            else:
                self._set_banner(str(res.get("error") or "Action cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Email action failed")

    @QtCore.Slot()
    def loadGmailDrafts(self: Any) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "conn_gmail_draft", {"action": "list", "max_results": 15}
            )

        def _ok(res: dict[str, Any]) -> None:
            if not res.get("success", False):
                return
            drafts = res.get("drafts") or []
            self._gmail_drafts_model.set_items(
                [
                    {
                        "itemId": str(d.get("draft_id") or d.get("id") or ""),
                        "to": str(d.get("to") or ""),
                        "subject": str(d.get("subject") or "(Untitled Draft)"),
                        "snippet": str(d.get("snippet") or ""),
                    }
                    for d in drafts
                ]
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Draft list failed", track_busy=False)

    @QtCore.Slot(str)
    def sendDraft(self: Any, draft_id: str) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "conn_gmail_draft", {"action": "send", "draft_id": draft_id}
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner("Sent draft cleanly.", "success")
                self.loadGmailDrafts()
            else:
                self._set_banner(str(res.get("error") or "Send cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Draft send failed")

    @QtCore.Slot(str)
    def deleteDraft(self: Any, draft_id: str) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "conn_gmail_draft", {"action": "delete", "draft_id": draft_id}
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner("Deleted draft.", "info")
                self.loadGmailDrafts()
            else:
                self._set_banner(str(res.get("error") or "Delete cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Draft delete failed")

    @QtCore.Slot(str)
    def loadCalendarEvents(self: Any, query: str) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "conn_gcal_list_events", {"query": query.strip(), "max_results": 20}
            )

        def _ok(res: dict[str, Any]) -> None:
            if not res.get("success", False):
                self._set_banner(str(res.get("error") or "Could not load calendar."), "warn")
                return
            events = res.get("events") or []
            self._calendar_events_model.set_items(
                [
                    {
                        "itemId": str(ev.get("id") or ""),
                        "summary": str(ev.get("summary") or "(No title)"),
                        "start": str(ev.get("start") or ""),
                        "end": str(ev.get("end") or ""),
                        "location": str(ev.get("location") or ""),
                        "description": str(ev.get("description") or ""),
                        "htmlLink": str(ev.get("htmlLink") or ""),
                    }
                    for ev in events
                ]
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Calendar load failed")

    @QtCore.Slot(str, str, str, str, str)
    def createCalendarEvent(
        self: Any, summary: str, start_iso: str, end_iso: str, location: str, description: str
    ) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr,
                "conn_gcal_create_event",
                {
                    "summary": summary.strip(),
                    "start_iso": start_iso.strip(),
                    "end_iso": end_iso.strip(),
                    "location": location.strip(),
                    "description": description.strip(),
                },
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner("Calendar event created.", "success")
                self.loadCalendarEvents("")
            else:
                self._set_banner(str(res.get("error") or "Event creation cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Create calendar event failed")

    @QtCore.Slot(str)
    def deleteCalendarEvent(self: Any, event_id: str) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "conn_gcal_manage", {"action": "delete", "event_id": event_id}
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner("Calendar event deleted.", "info")
                self.loadCalendarEvents("")
            else:
                self._set_banner(str(res.get("error") or "Delete cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Delete calendar event failed")

    @QtCore.Slot(str)
    def loadDriveFiles(self: Any, query: str) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr,
                "conn_gdrive_files",
                {"action": "list", "query": query.strip(), "max_results": 20},
            )

        def _ok(res: dict[str, Any]) -> None:
            if not res.get("success", False):
                self._set_banner(str(res.get("error") or "Could not load Google Drive."), "warn")
                return
            files = res.get("files") or []
            self._drive_files_model.set_items(
                [
                    {
                        "itemId": str(f.get("id") or ""),
                        "name": str(f.get("name") or "(Unnamed)"),
                        "mimeType": str(f.get("mimeType") or ""),
                        "modifiedTime": str(f.get("modifiedTime") or ""),
                        "sizeDisplay": format_bytes(int(f.get("size") or 0))
                        if f.get("size")
                        else "Cloud Doc",
                        "webViewLink": str(f.get("webViewLink") or ""),
                    }
                    for f in files
                ]
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Drive load failed")

    @QtCore.Slot(str, str)
    def downloadDriveFileToRag(self: Any, file_id: str, filename: str) -> None:
        safe_name = f"{Path(filename or 'drive_doc').stem}.txt"
        dest = str((self._settings.data_path / "rag_inbox" / safe_name).resolve())

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            res = await self._run_tool_on_loop(
                mgr,
                "conn_gdrive_files",
                {"action": "download_text", "file_id": file_id, "save_path": dest},
            )
            if res.get("success"):
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                await mgr.rag_manager.index_path(dest)
            return res

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner(f"Saved & indexed {safe_name} into Knowledge Base.", "success")
                self._refresh_rag_only()
            else:
                self._set_banner(str(res.get("error") or "Drive download cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Drive download failed")

    @QtCore.Slot(str)
    def searchContacts(self: Any, query: str) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr,
                "conn_google_people_tasks",
                {"action": "search_contacts", "query": query.strip(), "max_results": 20},
            )

        def _ok(res: dict[str, Any]) -> None:
            if not res.get("success", False):
                self._set_banner(str(res.get("error") or "Contacts lookup failed."), "warn")
                return
            rows = []
            for c in res.get("contacts") or []:
                emails = c.get("emails") or []
                phones = c.get("phones") or []
                rows.append(
                    {
                        "name": str(c.get("name") or "(Unnamed)"),
                        "email": str(emails[0] if emails else ""),
                        "phone": str(phones[0] if phones else ""),
                        "organization": str(c.get("organization") or ""),
                    }
                )
            self._contacts_model.set_items(rows)

        self._run_bg(_op, on_success=_ok, error_prefix="Contacts search failed")

    @QtCore.Slot()
    def loadProductivity(self: Any) -> None:
        mgr = self._manager
        if mgr is None:
            return
        alerts = mgr.productivity_store.list_alerts(
            statuses=("pending", "fired", "dismissed", "cancelled")
        )[:40]
        notes = mgr.productivity_store.list_notes_tasks(include_completed=True)[:60]
        self._alerts_model.set_items(
            [
                {
                    "itemId": int(a.id),
                    "kind": str(a.kind),
                    "label": str(a.title),
                    "status": str(a.status),
                    "triggerDisplay": str(a.to_dict().get("trigger_local", a.trigger_at_utc)),
                }
                for a in alerts
            ]
        )
        self._notes_model.set_items(
            [
                {
                    "itemId": int(n.id),
                    "kind": str(n.kind),
                    "content": str(n.content),
                    "completed": bool(n.completed),
                    "createdDisplay": str(n.created_at_utc[:16].replace("T", " ")),
                }
                for n in notes
            ]
        )

    @QtCore.Slot(str, str, str)
    def addReminderOrTimer(self: Any, kind: str, title: str, when_val: str) -> None:
        clean_title = title.strip() or "Reminder"
        clean_when = when_val.strip()

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            if kind == "timer":
                mins = int(float(clean_when or "5"))
                return await self._run_tool_on_loop(
                    mgr, "set_timer", {"duration_minutes": max(1, mins), "label": clean_title}
                )
            if kind == "alarm":
                return await self._run_tool_on_loop(
                    mgr, "set_alarm", {"time_str": clean_when, "label": clean_title}
                )
            return await self._run_tool_on_loop(
                mgr, "add_reminder", {"title": clean_title, "when": clean_when or "in 1 hour"}
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self.formCleared.emit("reminder_form")
                self.loadProductivity()
                self._set_banner(f"Added {kind}: {clean_title}.", "success")
            else:
                self._set_banner(str(res.get("error") or "Invalid schedule value."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Schedule item failed")

    @QtCore.Slot(int)
    def dismissAlert(self: Any, alert_id: int) -> None:
        mgr = self._manager
        if mgr is None:
            return
        aid = int(alert_id)
        prev_status = "pending"
        for a in mgr.productivity_store.list_alerts(statuses=("pending", "fired", "cancelled")):
            if int(a.id) == aid:
                prev_status = str(a.status)
                break
        mgr.productivity_store.update_alert_status(new_status="cancelled", alert_id=aid)
        self.loadProductivity()

        def _undo() -> None:
            if self._manager is not None:
                self._manager.productivity_store.update_alert_status(
                    new_status=prev_status, alert_id=aid
                )
                self.loadProductivity()
                self._set_banner("Restored alert.", "success")

        self._register_undo_toast("Alert dismissed.", _undo)

    @QtCore.Slot(str, str)
    def addNoteOrTask(self: Any, kind: str, content: str) -> None:
        mgr = self._manager
        clean = content.strip()
        if mgr is None or not clean:
            if mgr is None:
                self._set_banner("Assistant backend is not connected.", "warn")
            return
        k = "task" if kind == "task" else "note"
        mgr.productivity_store.add_note_task(kind=k, content=clean)
        self.formCleared.emit("note_input")
        self.loadProductivity()

    @QtCore.Slot(int)
    def completeTask(self: Any, item_id: int) -> None:
        mgr = self._manager
        if mgr is None:
            return
        mgr.productivity_store.complete_task(int(item_id))
        self.loadProductivity()

    @QtCore.Slot(int)
    def deleteNoteTask(self: Any, item_id: int) -> None:
        mgr = self._manager
        if mgr is None:
            return
        target_id = int(item_id)
        snapshot_kind = "note"
        snapshot_content = ""
        for item in mgr.productivity_store.list_notes_tasks(include_completed=True):
            if int(item.id) == target_id:
                snapshot_kind = str(item.kind)
                snapshot_content = str(item.content)
                break
        mgr.productivity_store.delete_note_task(target_id)
        self.loadProductivity()

        if snapshot_content:
            def _undo() -> None:
                if self._manager is not None:
                    self._manager.productivity_store.add_note_task(
                        kind=snapshot_kind, content=snapshot_content
                    )
                    self.loadProductivity()
                    self._set_banner("Restored note/task.", "success")

            self._register_undo_toast(f"Deleted {snapshot_kind}.", _undo)
