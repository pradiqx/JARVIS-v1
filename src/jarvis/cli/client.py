"""Unified async control client serving Standalone ASGI and Remote Attach WebSocket CLI."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import httpx
import websockets

from jarvis.cli.discovery import RuntimeSessionInfo
from jarvis.config.logging_setup import get_logger
from jarvis.web.routes_system import collect_telemetry_sync

if TYPE_CHECKING:
    from jarvis.web.server import WebControlServer

logger = get_logger("jarvis.cli.client")


class ControlClientError(RuntimeError):
    """Raised when a backend REST action fails or rejects parameters."""

    def __init__(self, message: str, status_code: int = 0) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ControlPacket:
    """Normalized realtime event envelope emitted to CLI shells and handlers."""

    type: str
    payload: dict[str, Any]


class ControlClient:
    """Single REST + Event stream adapter for both standalone ASGI and `--attach` WebSocket."""

    def __init__(
        self,
        *,
        mode: Literal["standalone", "attach"],
        web_server: WebControlServer | None = None,
        remote_info: RuntimeSessionInfo | None = None,
        serve_web: bool = False,
        telemetry_interval_seconds: float = 2.0,
        enable_telemetry_loop: bool = True,
    ) -> None:
        if mode == "standalone" and web_server is None:
            raise ValueError("Standalone ControlClient requires a WebControlServer.")
        if mode == "attach" and remote_info is None:
            raise ValueError("Attach ControlClient requires RuntimeSessionInfo.")

        self._mode = mode
        self._web_server = web_server
        self._remote_info = remote_info
        self._serve_web = bool(serve_web)
        self._telemetry_interval_s = max(0.5, float(telemetry_interval_seconds))
        self._enable_telemetry_loop = bool(enable_telemetry_loop)

        self._http: httpx.AsyncClient | None = None
        self._event_queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=512)
        self._ws_ready = asyncio.Event()
        self._bg_tasks: list[asyncio.Task[None]] = []
        self._closed = False
        self._ws_status: str = "in-process" if mode == "standalone" else "connecting"

    @property
    def mode(self) -> Literal["standalone", "attach"]:
        return self._mode

    @property
    def ws_status(self) -> str:
        return self._ws_status

    @property
    def web_server(self) -> WebControlServer | None:
        return self._web_server

    @property
    def target_url(self) -> str:
        if self._mode == "attach" and self._remote_info is not None:
            return self._remote_info.base_url
        if self._web_server is not None and self._web_server.base_url:
            return self._web_server.base_url
        return "in-process://asgi"

    async def open(self) -> None:
        """Initialize HTTP transport and live event pump without unnecessary ports."""
        self._closed = False
        if self._mode == "standalone":
            if self._web_server is None:
                raise RuntimeError("Standalone ControlClient requires a WebControlServer.")
            if self._serve_web:
                await self._web_server.start()
            else:
                self._web_server.subscribe_events_only()
            self._web_server.add_local_listener(self._event_queue)
            self._http = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self._web_server.app),
                base_url="http://127.0.0.1",
                headers={"Authorization": f"Bearer {self._web_server.auth.launch_token}"},
                timeout=60.0,
            )
            self._ws_status = "live (web + local)" if self._serve_web else "live (in-process)"
            if self._enable_telemetry_loop:
                self._bg_tasks.append(asyncio.create_task(self._standalone_telemetry_loop()))
        else:
            if self._remote_info is None:
                raise RuntimeError("Remote ControlClient requires RuntimeSessionInfo.")
            self._http = httpx.AsyncClient(
                base_url=self._remote_info.base_url,
                headers={"Authorization": f"Bearer {self._remote_info.launch_token}"},
                timeout=60.0,
            )
            self._ws_ready.clear()
            self._bg_tasks.append(asyncio.create_task(self._remote_ws_loop()))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._ws_ready.wait(), timeout=2.0)

    async def close(self) -> None:
        """Stop event pumps, close HTTP transport, and detach from WebControlServer cleanly."""
        self._closed = True
        for task in self._bg_tasks:
            task.cancel()
        for task in self._bg_tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._bg_tasks.clear()

        if self._mode == "standalone" and self._web_server is not None:
            self._web_server.remove_local_listener(self._event_queue)
            if self._serve_web:
                await self._web_server.stop()
            else:
                self._web_server.unsubscribe_events_only()

        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def push_local_event(self, msg_type: str, payload: dict[str, Any]) -> None:
        """Push a synthetic or metrics event cleanly onto the CLI event stream."""
        with contextlib.suppress(asyncio.QueueFull):
            self._event_queue.put_nowait((msg_type, payload))

    async def _standalone_telemetry_loop(self) -> None:
        if self._web_server is None:
            raise RuntimeError("Standalone ControlClient requires a WebControlServer.")
        mgr = self._web_server.session_manager
        while not self._closed:
            try:
                data = await asyncio.to_thread(collect_telemetry_sync, mgr)
                self.push_local_event("telemetry", data)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("standalone_telemetry_loop_error", error=repr(exc))
            await asyncio.sleep(self._telemetry_interval_s)

    async def _remote_ws_loop(self) -> None:
        if self._remote_info is None:
            raise RuntimeError("Remote ControlClient requires RuntimeSessionInfo.")
        ws_url = self._remote_info.ws_url
        while not self._closed:
            try:
                self._ws_status = "connecting"
                async with websockets.connect(ws_url, open_timeout=4.0) as ws:
                    self._ws_status = "connected"
                    self._ws_ready.set()
                    self.push_local_event("ws_status", {"status": "connected"})
                    while not self._closed:
                        raw = await ws.recv()
                        pkt = json.loads(raw)
                        if isinstance(pkt, dict) and "type" in pkt:
                            self.push_local_event(
                                str(pkt["type"]),
                                dict(pkt.get("payload") or {}),
                            )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._ws_status = "reconnecting"
                self.push_local_event("ws_status", {"status": "reconnecting", "error": str(exc)})
                await asyncio.sleep(1.5)

    async def events(self) -> AsyncIterator[ControlPacket]:
        """Yield live ControlPacket events until closed."""
        while not self._closed:
            msg_type, payload = await self._event_queue.get()
            yield ControlPacket(type=msg_type, payload=payload)

    async def _req(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self._http is None:
            raise ControlClientError("ControlClient is not open.")
        resp = await self._http.request(method, path, json=json_body, params=params)
        if resp.status_code >= 400:
            err_msg = f"HTTP {resp.status_code}"
            with contextlib.suppress(Exception):
                parsed = resp.json()
                if isinstance(parsed, dict) and parsed.get("error"):
                    err_msg = str(parsed["error"])
            raise ControlClientError(err_msg, status_code=resp.status_code)
        try:
            data = resp.json()
            return data if isinstance(data, dict) else {"data": data}
        except Exception:
            return {"text": resp.text}

    async def _req_bytes(self, path: str, *, params: dict[str, Any] | None = None) -> bytes:
        if self._http is None:
            raise ControlClientError("ControlClient is not open.")
        resp = await self._http.get(path, params=params)
        if resp.status_code >= 400:
            raise ControlClientError(f"HTTP {resp.status_code}", status_code=resp.status_code)
        return resp.content

    # ---- Session & Telemetry ----
    async def get_state(self) -> dict[str, Any]:
        return await self._req("GET", "/api/state")

    async def session_action(self, action: str, **extra: Any) -> dict[str, Any]:
        return await self._req("POST", "/api/session/action", json_body={"action": action, **extra})

    async def send_text(self, text: str) -> dict[str, Any]:
        return await self._req("POST", "/api/session/text", json_body={"text": text})

    async def reconnect_brain(self) -> dict[str, Any]:
        return await self._req("POST", "/api/session/reconnect")

    async def resolve_confirmation(self, request_id: str, approved: bool) -> dict[str, Any]:
        return await self._req(
            "POST",
            f"/api/confirmations/{request_id}/resolve",
            json_body={"approved": approved},
        )

    async def get_telemetry(self) -> dict[str, Any]:
        return await self._req("GET", "/api/telemetry")

    async def get_env_diagnostics(self) -> dict[str, Any]:
        return await self._req("GET", "/api/diagnostics/env")

    async def get_logs(
        self, *, limit: int = 120, level: str = "all", q: str = ""
    ) -> dict[str, Any]:
        return await self._req("GET", "/api/logs", params={"limit": limit, "level": level, "q": q})

    # ---- Productivity & PC Control ----
    async def get_productivity(self) -> dict[str, Any]:
        return await self._req("GET", "/api/productivity")

    async def create_alert(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/productivity/alerts", json_body=payload)

    async def update_alert(self, alert_id: int, action: str = "dismiss") -> dict[str, Any]:
        return await self._req(
            "POST", f"/api/productivity/alerts/{alert_id}", json_body={"action": action}
        )

    async def create_note_task(self, kind: str, content: str) -> dict[str, Any]:
        return await self._req(
            "POST", "/api/productivity/notes", json_body={"kind": kind, "content": content}
        )

    async def complete_note_task(self, item_id: int) -> dict[str, Any]:
        return await self._req("PATCH", f"/api/productivity/notes/{item_id}")

    async def delete_note_task(self, item_id: int) -> dict[str, Any]:
        return await self._req("DELETE", f"/api/productivity/notes/{item_id}")

    async def get_pc_status(self) -> dict[str, Any]:
        return await self._req("GET", "/api/pc/status")

    async def set_volume(
        self, *, level: int | None = None, muted: bool | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if level is not None:
            body["level"] = level
        if muted is not None:
            body["muted"] = muted
        return await self._req("POST", "/api/pc/volume", json_body=body)

    async def set_brightness(self, level: int) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/brightness", json_body={"level": level})

    async def control_media(self, action: str) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/media", json_body={"action": action})

    async def focus_window(self, hwnd: int) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/windows/focus", json_body={"hwnd": hwnd})

    async def close_window(self, target: str) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/windows/close", json_body={"target": target})

    async def list_pc_apps(self) -> dict[str, Any]:
        return await self._req("GET", "/api/pc/apps")

    async def launch_pc_app(self, app_name: str) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/apps/launch", json_body={"app_name": app_name})

    async def pc_power(self, action: str, delay_seconds: int = 0) -> dict[str, Any]:
        return await self._req(
            "POST", "/api/pc/power", json_body={"action": action, "delay_seconds": delay_seconds}
        )

    async def control_browser(self, action: str, **kwargs: Any) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/browser", json_body={"action": action, **kwargs})

    async def list_files(self, path: str = "") -> dict[str, Any]:
        params = {"path": path} if path else None
        return await self._req("GET", "/api/pc/files", params=params)

    async def read_file(self, path: str) -> dict[str, Any]:
        return await self._req("GET", "/api/pc/files/read", params={"path": path})

    async def delete_file(self, path: str) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/files/delete", json_body={"path": path})

    async def get_clipboard(self) -> dict[str, Any]:
        return await self._req("GET", "/api/pc/clipboard")

    async def set_clipboard(self, text: str) -> dict[str, Any]:
        return await self._req("POST", "/api/pc/clipboard", json_body={"text": text})

    # ---- Memory, RAG, Vision, Tools, Security & Audit ----
    async def get_memory(self, q: str = "") -> dict[str, Any]:
        return await self._req("GET", "/api/memory", params={"q": q} if q else None)

    async def upsert_memory_fact(
        self, key: str, value: str, category: str = "general"
    ) -> dict[str, Any]:
        return await self._req(
            "POST", "/api/memory/fact", json_body={"key": key, "value": value, "category": category}
        )

    async def delete_memory_item(self, mem_id: int, kind: str = "profile") -> dict[str, Any]:
        return await self._req("DELETE", f"/api/memory/{mem_id}", params={"kind": kind})

    async def memory_action(self, action: str, **body: Any) -> dict[str, Any]:
        return await self._req("POST", f"/api/memory/action/{action}", json_body=body)

    async def get_rag(self) -> dict[str, Any]:
        return await self._req("GET", "/api/rag")

    async def rag_action(self, action: str, **body: Any) -> dict[str, Any]:
        return await self._req("POST", f"/api/rag/{action}", json_body=body)

    async def delete_rag_doc(self, doc_id: int | str) -> dict[str, Any]:
        return await self._req("DELETE", f"/api/rag/{doc_id}")

    async def get_vision_status(self) -> dict[str, Any]:
        return await self._req("GET", "/api/vision/status")

    async def vision_action(self, action: str, **body: Any) -> dict[str, Any]:
        return await self._req("POST", f"/api/vision/{action}", json_body=body)

    async def get_vision_preview_bytes(self) -> bytes:
        return await self._req_bytes("/api/vision/preview.jpg")

    async def get_tools(self, q: str = "") -> dict[str, Any]:
        return await self._req("GET", "/api/tools", params={"q": q} if q else None)

    async def execute_tool(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        return await self._req(
            "POST", "/api/tools/execute", json_body={"tool_name": tool_name, "args": args}
        )

    async def get_guardrails(self) -> dict[str, Any]:
        return await self._req("GET", "/api/security/guardrails")

    async def save_guardrails(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("PUT", "/api/security/guardrails", json_body=payload)

    async def set_tool_tier(
        self, tool_name: str = "", tier: str = "default", *, reset_all: bool = False
    ) -> dict[str, Any]:
        return await self._req(
            "POST",
            "/api/security/tool-tier",
            json_body={"tool_name": tool_name, "tier": tier, "reset_all": reset_all},
        )

    async def get_audit(
        self, *, q: str = "", tier: str = "", decision: str = "", limit: int = 120
    ) -> dict[str, Any]:
        return await self._req(
            "GET",
            "/api/audit",
            params={"q": q, "tier": tier, "decision": decision, "limit": limit},
        )

    async def get_audit_stats(self) -> dict[str, Any]:
        return await self._req("GET", "/api/audit/stats")

    async def export_audit_bytes(self, fmt: Literal["json", "csv"] = "json") -> bytes:
        return await self._req_bytes("/api/audit/export", params={"format": fmt})

    # ---- Workflows, Plugins, MCP, Extensions, Settings & Onboarding ----
    async def get_workflows(self) -> dict[str, Any]:
        return await self._req("GET", "/api/workflows")

    async def save_workflow(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/workflows", json_body=payload)

    async def workflow_action(self, wid: str, action: str, **extra: Any) -> dict[str, Any]:
        if action == "delete":
            return await self._req("DELETE", f"/api/workflows/{wid}")
        return await self._req(
            "POST", f"/api/workflows/{wid}", json_body={"action": action, **extra}
        )

    async def get_plugins(self) -> dict[str, Any]:
        return await self._req("GET", "/api/plugins")

    async def plugin_action(self, action: str, plugin_id: str = "", **extra: Any) -> dict[str, Any]:
        return await self._req(
            "POST",
            "/api/plugins/action",
            json_body={"action": action, "plugin_id": plugin_id, **extra},
        )

    async def get_mcp(self) -> dict[str, Any]:
        return await self._req("GET", "/api/mcp")

    async def save_mcp(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/mcp", json_body={"config": cfg})

    async def mcp_action(self, server_id: str, action: str, **extra: Any) -> dict[str, Any]:
        if action == "delete":
            return await self._req("DELETE", f"/api/mcp/{server_id}")
        return await self._req(
            "POST", f"/api/mcp/{server_id}", json_body={"action": action, **extra}
        )

    async def get_extensions(self) -> dict[str, Any]:
        return await self._req("GET", "/api/extensions/overview")

    async def gallery_action(self, preset_id: str, action: str, **extra: Any) -> dict[str, Any]:
        return await self._req(
            "POST",
            "/api/gallery/action",
            json_body={"preset_id": preset_id, "action": action, **extra},
        )

    async def save_rest_connector(
        self, cfg: dict[str, Any], secrets: dict[str, str] | None = None
    ) -> dict[str, Any]:
        return await self._req(
            "POST", "/api/rest-connectors", json_body={"config": cfg, "secrets": secrets or {}}
        )

    async def rest_connector_action(
        self, connector_id: str, *, delete: bool = False, enabled: bool = True
    ) -> dict[str, Any]:
        if delete:
            return await self._req("DELETE", f"/api/rest-connectors/{connector_id}")
        return await self._req(
            "POST", f"/api/rest-connectors/{connector_id}", json_body={"enabled": enabled}
        )

    async def get_settings(self) -> dict[str, Any]:
        return await self._req("GET", "/api/settings")

    async def patch_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("PATCH", "/api/settings", json_body=payload)

    async def get_audio_devices(self) -> dict[str, Any]:
        return await self._req("GET", "/api/audio/devices")

    async def get_voices(self, lang: str = "", q: str = "") -> dict[str, Any]:
        return await self._req("GET", "/api/voices", params={"lang": lang, "q": q})

    async def set_gemini_key(self, api_key: str) -> dict[str, Any]:
        return await self._req("POST", "/api/secrets/gemini-key", json_body={"api_key": api_key})

    async def delete_gemini_key(self) -> dict[str, Any]:
        return await self._req("DELETE", "/api/secrets/gemini-key")

    async def get_onboarding(self) -> dict[str, Any]:
        return await self._req("GET", "/api/onboarding")

    async def onboarding_action(self, action: str, **body: Any) -> dict[str, Any]:
        return await self._req("POST", f"/api/onboarding/{action}", json_body=body)

    # ---- Google Workspace (Gmail, Calendar, Drive, Contacts & Tasks) ----
    async def get_workspace_status(self) -> dict[str, Any]:
        return await self._req("GET", "/api/workspace/status")

    async def gmail_list(
        self, *, q: str = "", label: str = "INBOX", max_results: int = 15
    ) -> dict[str, Any]:
        return await self._req(
            "GET",
            "/api/workspace/gmail/messages",
            params={"q": q, "label": label, "max_results": max_results},
        )

    async def gmail_read(self, message_id: str, *, include_thread: bool = False) -> dict[str, Any]:
        return await self._req(
            "GET",
            f"/api/workspace/gmail/message/{message_id}",
            params={"include_thread": "true" if include_thread else "false"},
        )

    async def gmail_save_attachment(
        self,
        message_id: str,
        attachment_name: str,
        *,
        save_path: str = "",
        index_to_rag: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "message_id": message_id,
            "attachment_name": attachment_name,
            "index_to_rag": index_to_rag,
        }
        if save_path:
            body["save_path"] = save_path
        return await self._req("POST", "/api/workspace/gmail/attachment", json_body=body)

    async def gmail_drafts(self, max_results: int = 10) -> dict[str, Any]:
        return await self._req(
            "GET", "/api/workspace/gmail/drafts", params={"max_results": max_results}
        )

    async def gmail_draft_manage(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/workspace/gmail/draft", json_body=payload)

    async def gmail_send(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/workspace/gmail/send", json_body=payload)

    async def gmail_modify(
        self, message_id: str, action: str, label_name: str = ""
    ) -> dict[str, Any]:
        return await self._req(
            "POST",
            "/api/workspace/gmail/modify",
            json_body={"message_id": message_id, "action": action, "label_name": label_name},
        )

    async def calendar_list(self, *, q: str = "", max_results: int = 15) -> dict[str, Any]:
        return await self._req(
            "GET",
            "/api/workspace/calendar",
            params={"q": q, "max_results": max_results},
        )

    async def calendar_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/workspace/calendar", json_body=payload)

    async def drive_list(self, *, q: str = "", max_results: int = 20) -> dict[str, Any]:
        return await self._req(
            "GET", "/api/workspace/drive", params={"q": q, "max_results": max_results}
        )

    async def drive_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/workspace/drive", json_body=payload)

    async def contacts_tasks_list(
        self, *, action: str = "list_tasks", q: str = ""
    ) -> dict[str, Any]:
        return await self._req(
            "GET", "/api/workspace/contacts_tasks", params={"action": action, "q": q}
        )

    async def contacts_tasks_action(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/workspace/contacts_tasks", json_body=payload)

    async def telegram_status(self) -> dict[str, Any]:
        return await self._req("GET", "/api/workspace/telegram/status")

    async def telegram_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._req("POST", "/api/workspace/telegram/config", json_body=payload)

    async def telegram_pair(self) -> dict[str, Any]:
        return await self._req("POST", "/api/workspace/telegram/pair", json_body={})


__all__ = ["ControlClient", "ControlClientError", "ControlPacket"]
