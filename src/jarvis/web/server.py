"""Embedded Starlette + Uvicorn ASGI Control Server with live EventBus WebSocket streaming."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import socket
from pathlib import Path
from typing import TYPE_CHECKING, Any

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from jarvis.cli.discovery import clear_runtime_session, write_runtime_session
from jarvis.config import describe_gemini_key_source, save_user_settings
from jarvis.config.logging_setup import get_logger
from jarvis.core.events import (
    AssistantState,
    AssistantStateChangedEvent,
    AudioLevelEvent,
    ConfirmationRequiredEvent,
    ConfirmationResponseEvent,
    ConnectorsUpdatedEvent,
    MCPUpdatedEvent,
    MemoryUpdatedEvent,
    PluginsUpdatedEvent,
    RagUpdatedEvent,
    ReminderTriggeredEvent,
    ScreenVisionStatusEvent,
    SystemAlertEvent,
    ToolCallRequestedEvent,
    ToolResultEvent,
    TranscriptEvent,
    WorkflowTriggeredEvent,
    WorkflowUpdatedEvent,
)
from jarvis.web.auth import WebAuthManager
from jarvis.web.gui_controller import GuiAutonomousController
from jarvis.web.routes_extensions import build_extension_routes
from jarvis.web.routes_gui import build_gui_routes
from jarvis.web.routes_pc import build_pc_routes
from jarvis.web.routes_system import build_system_routes, collect_telemetry_sync
from jarvis.web.routes_workspace import build_workspace_routes

if TYPE_CHECKING:
    from jarvis.brain.session_manager import SessionManager
    from jarvis.core.event_bus import Subscription

logger = get_logger("jarvis.web.server")
STATIC_DIR = Path(__file__).resolve().parent / "static"


class _NoSignalUvicornServer(uvicorn.Server):
    """Avoid mutating OS signal handlers when embedded inside SessionManager/Qt worker thread."""

    def install_signal_handlers(self) -> None:
        return None


def _bind_loopback_socket(host: str, preferred_port: int) -> tuple[socket.socket, int]:
    """Bind strictly to loopback host trying preferred_port..preferred_port+24."""
    for candidate in range(preferred_port, preferred_port + 25):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind((host, candidate))
            sock.listen(64)
            sock.setblocking(False)
            return (sock, int(sock.getsockname()[1]))
        except OSError:
            sock.close()
    # Final fallback: ephemeral port assigned cleanly by OS
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((host, 0))
    sock.listen(64)
    sock.setblocking(False)
    return (sock, int(sock.getsockname()[1]))


class _AuthGuardMiddleware(BaseHTTPMiddleware):
    """Enforces loopback Host/Origin + auth on all /api routes; swaps ?token= on GET /."""

    def __init__(self, app: Any, auth: WebAuthManager) -> None:
        super().__init__(app)
        self._auth = auth

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        ok, reason = self._auth.check_http_origin_and_host(request)
        if not ok:
            return JSONResponse({"error": reason}, status_code=403)

        path = request.url.path
        if path.startswith("/api/"):
            if not self._auth.is_http_authenticated(request):
                return JSONResponse(
                    {"error": "Unauthorized JARVIS Control Panel request."}, status_code=401
                )
            return await call_next(request)

        # GET /?token=... strips secret from address bar via 302 redirect & HttpOnly cookie
        if path == "/" and self._auth.has_valid_bootstrap_token(request):
            resp = RedirectResponse(url="/", status_code=302)
            self._auth.set_session_cookie(resp)
            return resp

        if path == "/" and not self._auth.is_http_authenticated(request):
            return Response(
                content=(
                    "<html><body style='background:#060A12;color:#CFE8F5;"
                    "font-family:sans-serif;padding:40px;'>"
                    "<h2>JARVIS Control Studio</h2>"
                    "<p>Authentication token required. Launch via JARVIS System Tray, "
                    "Ctrl+Shift+J, or <code>uv run python -m jarvis.main --gui</code>.</p>"
                    "</body></html>"
                ),
                status_code=401,
                media_type="text/html",
            )

        return await call_next(request)


class WebControlServer:
    """Hosts the Complete Unified Control Center REST/WebSocket API alongside SessionManager."""

    def __init__(
        self,
        session_manager: SessionManager,
        *,
        auth: WebAuthManager | None = None,
        gui_controller: GuiAutonomousController | None = None,
        record_runtime_file: bool = True,
    ) -> None:
        self._mgr = session_manager
        self._auth = auth or WebAuthManager()
        self._record_runtime_file = record_runtime_file
        self._ws_clients: set[WebSocket] = set()
        self._local_listeners: set[asyncio.Queue[tuple[str, dict[str, Any]]]] = set()
        self._gui_controller = gui_controller or GuiAutonomousController(
            state_path=session_manager.settings.data_path / "gui_state.json",
            settings=session_manager.settings,
            tool_executor=getattr(session_manager, "tool_executor", None),
        )
        self._gui_controller.set_broadcast_fn(self._broadcast_ws)
        self._gui_controller.set_client_count_fn(lambda: len(self._ws_clients))
        self._app = self._build_app()

        self._socket: socket.socket | None = None
        self._port: int = 0
        self._server: _NoSignalUvicornServer | None = None
        self._serve_task: asyncio.Task[None] | None = None
        self._telemetry_task: asyncio.Task[None] | None = None
        self._subscriptions: list[Subscription] = []
        self._running = False

        self._recent_transcripts: list[dict[str, Any]] = []
        self._pending_confirmations: dict[str, dict[str, Any]] = {}
        self._last_ttfa_ms: int = -1

    @property
    def session_manager(self) -> SessionManager:
        return self._mgr

    @property
    def auth(self) -> WebAuthManager:
        return self._auth

    @property
    def gui_controller(self) -> GuiAutonomousController:
        return self._gui_controller

    @property
    def port(self) -> int:
        return self._port

    @property
    def base_url(self) -> str:
        host = self._mgr.settings.web.host
        return f"http://{host}:{self._port}" if self._port else ""

    @property
    def launch_url(self) -> str:
        if not self._port:
            return ""
        return f"{self.base_url}/?token={self._auth.launch_token}"

    @property
    def app(self) -> Starlette:
        """Expose ASGI app cleanly for Starlette/FastAPI TestClient tests."""
        return self._app

    def _build_snapshot(self) -> dict[str, Any]:
        s = self._mgr.settings
        src, conflict = describe_gemini_key_source(s.env_file_path, dpapi_path=s.secrets_dpapi_path)
        return {
            "state": self._mgr.state.value,
            "is_offline": self._mgr.is_offline,
            "muted": self._mgr.muted,
            "incognito": self._mgr.memory_manager.incognito,
            "vision": self._mgr.vision_controller.stats,
            "language_mode": s.brain.language_mode,
            "persona_register": s.brain.persona_register,
            "gemini_safety_mode": s.brain.gemini_safety_mode,
            "custom_instructions": s.brain.custom_instructions,
            "thinking_level": s.brain.thinking_level,
            "voice_name": s.brain.voice_name,
            "ollama_model": s.offline.ollama_model,
            "enable_google_search": s.brain.enable_google_search,
            "echo_guard_mode": self._mgr.echo_guard.mode,
            "ttfa_ms": self._last_ttfa_ms,
            "has_gemini_api_key": s.has_gemini_api_key,
            "gemini_key_source": src,
            "gemini_key_conflict": conflict,
            "rag_stats": self._mgr.rag_manager.stats(),
            "rag_auto_inject": s.rag.auto_inject_context,
            "plugins_loaded": self._mgr.plugin_manager.loaded_count(),
            "mcp_connected": self._mgr.mcp_manager.connected_count(),
            "workflows_enabled": self._mgr.workflow_engine.enabled_count(),
            "connectors_count": len(self._mgr.connector_manager.list_custom_connectors()),
            "browser_connected": bool(self._mgr.browser_manager.status().get("connected", False)),
            "tools_count": len(self._mgr.tool_registry.list_tools()),
            "transcripts": list(self._recent_transcripts[-120:]),
            "pending_confirmations": list(self._pending_confirmations.values()),
            "web_url": self.base_url,
            "theme": s.web.theme,
            "reduced_motion": s.web.reduced_motion,
            "hud_sfx_enabled": s.web.hud_sfx_enabled,
            "sidebar_collapsed": s.web.sidebar_collapsed,
            "developer_mode": s.web.developer_mode,
            "safety_preset": s.web.safety_preset,
            "onboarding_completed": s.onboarding.completed,
            "hotkey": s.gui.hotkey,
            "gui_state": self._gui_controller.get_state(),
        }

    def add_local_listener(self, queue: asyncio.Queue[tuple[str, dict[str, Any]]]) -> None:
        """Subscribe an in-process async queue to live EventBus broadcasts."""
        self._local_listeners.add(queue)

    def remove_local_listener(self, queue: asyncio.Queue[tuple[str, dict[str, Any]]]) -> None:
        """Unsubscribe an in-process async queue from EventBus broadcasts."""
        self._local_listeners.discard(queue)

    async def _broadcast_ws(self, msg_type: str, payload: dict[str, Any]) -> None:
        for listener in list(self._local_listeners):
            try:
                listener.put_nowait((msg_type, payload))
            except asyncio.QueueFull:
                with contextlib.suppress(asyncio.QueueEmpty):
                    listener.get_nowait()
                with contextlib.suppress(asyncio.QueueFull):
                    listener.put_nowait((msg_type, payload))
        if not self._ws_clients:
            return
        frame = json.dumps({"type": msg_type, "payload": payload}, ensure_ascii=False)
        dead: list[WebSocket] = []
        for ws in list(self._ws_clients):
            try:
                await ws.send_text(frame)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._ws_clients.discard(ws)

    def _record_transcript(self, speaker: str, text: str, language: str, is_final: bool) -> None:
        if speaker in {"user", "jarvis"} and not is_final and self._recent_transcripts:
            last = self._recent_transcripts[-1]
            if last.get("speaker") == speaker and not last.get("is_final", True):
                last["text"] = last["text"] + text
                last["language"] = language
                return
        self._recent_transcripts.append(
            {"speaker": speaker, "text": text, "language": language, "is_final": is_final}
        )
        if len(self._recent_transcripts) > 150:
            self._recent_transcripts = self._recent_transcripts[-150:]

    def _build_app(self) -> Starlette:
        async def index_page(_request: Request) -> Response:
            index_file = STATIC_DIR / "index.html"
            if not index_file.exists():
                return Response("Control Center assets missing.", status_code=500)
            return FileResponse(index_file, media_type="text/html")

        async def get_state(_request: Request) -> Response:
            return JSONResponse(self._build_snapshot())

        async def session_action(request: Request) -> Response:
            try:
                body = await request.json()
            except Exception:
                body = {}
            action = str(body.get("action") or "").strip().lower()
            if action == "wake":
                await self._mgr.wake_up(reason="web_panel")
            elif action == "sleep":
                await self._mgr.go_to_sleep(reason="web_panel")
            elif action == "stop":
                await self._mgr.stop_speaking()
            elif action == "mute":
                self._mgr.muted = True
            elif action == "unmute":
                self._mgr.muted = False
            elif action == "offline":
                await self._mgr.enter_offline_mode(reason="web_panel", pinned=True)
            elif action == "online":
                await self._mgr.switch_to_online_mode(reason="web_panel")
            elif action == "incognito":
                want = bool(body.get("enabled", not self._mgr.memory_manager.incognito))
                await self._mgr.memory_manager.set_incognito(want)
            elif action == "end_audio":
                await self._mgr.active_engine.send_audio_end()
            elif action == "reconnect":
                await self._mgr.reconnect_with_updated_config()
            elif action == "privacy_mode":
                want_privacy = bool(body.get("enabled", True))
                if want_privacy:
                    res = await self._mgr.panic_privacy_lockdown()
                    return JSONResponse(res)
                self._mgr.muted = False
                await self._mgr.memory_manager.set_incognito(False)
                await self._mgr._bus.publish(
                    SystemAlertEvent(
                        level="info",
                        message="Privacy Mode disabled: Mic unmuted and private memory turned off.",
                        source="security.panic",
                    )
                )
                return JSONResponse(
                    {
                        "vision_enabled": self._mgr.vision_controller.enabled,
                        "incognito": self._mgr.memory_manager.incognito,
                        "muted": self._mgr.muted,
                    }
                )
            elif action == "panic_privacy":
                res = await self._mgr.panic_privacy_lockdown()
                return JSONResponse(res)
            else:
                return JSONResponse(
                    {"error": f"Unknown session action '{action}'."}, status_code=400
                )
            return JSONResponse(
                {"ok": True, "state": self._mgr.state.value, "muted": self._mgr.muted}
            )

        async def session_text(request: Request) -> Response:
            try:
                body = await request.json()
            except Exception:
                body = {}
            text = str(body.get("text") or "").strip()
            if not text:
                return JSONResponse({"error": "Empty message."}, status_code=400)
            if text.startswith("/save"):
                saved = await asyncio.to_thread(save_user_settings, self._mgr.settings)
                return JSONResponse({"ok": True, "saved_path": str(saved)})
            await self._mgr.send_text(text)
            return JSONResponse({"ok": True})

        async def session_reconnect(_request: Request) -> Response:
            await self._mgr.reconnect_with_updated_config()
            return JSONResponse(
                {"ok": True, "state": self._mgr.state.value, "is_offline": self._mgr.is_offline}
            )

        async def resolve_confirmation(request: Request) -> Response:
            req_id = request.path_params["request_id"]
            try:
                body = await request.json()
            except Exception:
                body = {}
            approved = bool(body.get("approved", False))
            resolved = await self._mgr.confirmation_broker.resolve(
                approved=approved, channel="gui", request_id=req_id
            )
            if resolved:
                self._pending_confirmations.pop(req_id, None)
            return JSONResponse({"resolved": resolved, "request_id": req_id, "approved": approved})

        async def ws_endpoint(websocket: WebSocket) -> None:
            if not self._auth.is_ws_authenticated(websocket):
                await websocket.close(code=1008)
                return
            await websocket.accept()
            self._ws_clients.add(websocket)
            try:
                await websocket.send_text(
                    json.dumps({"type": "snapshot", "payload": self._build_snapshot()})
                )
                while True:
                    # Drain client keepalive pings and handle bidirectional GUI messages
                    msg = await websocket.receive_text()
                    if msg == "ping":
                        await websocket.send_text('{"type":"pong","payload":{}}')
                        continue
                    try:
                        frame = json.loads(msg)
                    except ValueError:
                        continue
                    if not isinstance(frame, dict):
                        continue
                    msg_type = str(frame.get("type") or "").strip()
                    payload = frame.get("payload")
                    if not isinstance(payload, dict):
                        payload = {}
                    if msg_type == "gui_client_state":
                        self._gui_controller.update_client_state(payload)
                    elif msg_type == "gui_ack":
                        raw_data = payload.get("data")
                        self._gui_controller.resolve_ack(
                            str(payload.get("cmd_id") or ""),
                            bool(payload.get("ok", False)),
                            str(payload.get("detail") or ""),
                            raw_data if isinstance(raw_data, dict) else None,
                        )
                    elif msg_type == "gui_user_action":
                        await self._gui_controller.handle_user_action(payload)
            except WebSocketDisconnect:
                pass
            except Exception as exc:
                logger.debug("ws_client_loop_ended", error=repr(exc))
            finally:
                self._ws_clients.discard(websocket)

        routes: list[Any] = [
            Route("/", index_page, methods=["GET"]),
            Route("/api/state", get_state, methods=["GET"]),
            Route("/api/session/action", session_action, methods=["POST"]),
            Route("/api/session/text", session_text, methods=["POST"]),
            Route("/api/session/reconnect", session_reconnect, methods=["POST"]),
            Route(
                "/api/confirmations/{request_id}/resolve", resolve_confirmation, methods=["POST"]
            ),
            WebSocketRoute("/ws", ws_endpoint),
            *build_gui_routes(self),
            *build_system_routes(self),
            *build_extension_routes(self),
            *build_pc_routes(self),
            *build_workspace_routes(self),
            Mount(
                "/assets",
                StaticFiles(directory=str(STATIC_DIR / "assets"), check_dir=False),
                name="assets",
            ),
            Mount(
                "/static",
                StaticFiles(directory=str(STATIC_DIR), check_dir=False),
                name="static",
            ),
        ]

        return Starlette(
            routes=routes,
            middleware=[Middleware(_AuthGuardMiddleware, auth=self._auth)],
        )

    def _subscribe_events(self) -> None:
        bus = self._mgr._bus

        async def _on_confirm_req(e: ConfirmationRequiredEvent) -> None:
            item = {
                "request_id": e.request_id,
                "tool_name": e.tool_name,
                "risk_tier": e.risk_tier,
                "summary": e.summary,
                "timeout_seconds": int(e.timeout_seconds),
                "arguments": dict(e.arguments or {}),
                "step": int(getattr(e, "step", 1)),
                "total_steps": int(getattr(e, "total_steps", 1)),
                "warning_message": str(getattr(e, "warning_message", "") or ""),
            }
            self._pending_confirmations[e.request_id] = item
            await self._broadcast_ws("confirm_req", item)

        async def _on_confirm_resp(e: ConfirmationResponseEvent) -> None:
            self._pending_confirmations.pop(e.request_id, None)
            await self._broadcast_ws(
                "confirm_resp",
                {"request_id": e.request_id, "approved": e.approved, "channel": e.channel},
            )

        async def _on_transcript(e: TranscriptEvent) -> None:
            self._record_transcript(e.speaker, e.text, e.language or "", e.is_final)
            await self._broadcast_ws(
                "transcript",
                {
                    "speaker": e.speaker,
                    "text": e.text,
                    "language": e.language or "",
                    "is_final": e.is_final,
                },
            )

        self._subscriptions = [
            bus.subscribe(
                AssistantStateChangedEvent,
                lambda e: self._broadcast_ws(
                    "state",
                    {
                        "state": e.current.value,
                        "previous": e.previous.value,
                        "reason": e.reason,
                        "is_offline": e.current == AssistantState.OFFLINE_MODE,
                    },
                ),
            ),
            bus.subscribe(
                AudioLevelEvent,
                lambda e: self._broadcast_ws(
                    "audio_level", {"direction": e.direction, "rms": round(float(e.rms), 4)}
                ),
            ),
            bus.subscribe(TranscriptEvent, _on_transcript),
            bus.subscribe(
                SystemAlertEvent,
                lambda e: self._broadcast_ws(
                    "alert", {"level": e.level, "message": e.message, "source": e.source}
                ),
            ),
            bus.subscribe(ConfirmationRequiredEvent, _on_confirm_req),
            bus.subscribe(ConfirmationResponseEvent, _on_confirm_resp),
            bus.subscribe(
                ToolCallRequestedEvent,
                lambda e: self._broadcast_ws(
                    "tool_req", {"tool_name": e.tool_name, "risk_tier": e.risk_tier}
                ),
            ),
            bus.subscribe(
                ToolResultEvent,
                lambda e: self._broadcast_ws(
                    "tool_res",
                    {
                        "tool_name": e.tool_name,
                        "success": e.success,
                        "summary": e.summary,
                        "data": dict(e.data or {}),
                    },
                ),
            ),
            bus.subscribe(
                ScreenVisionStatusEvent,
                lambda e: self._broadcast_ws(
                    "vision",
                    {
                        "enabled": e.enabled,
                        "streaming": e.streaming,
                        "target": e.target,
                        "reason": e.reason,
                    },
                ),
            ),
            bus.subscribe(
                MemoryUpdatedEvent,
                lambda e: self._broadcast_ws(
                    "memory", {"operation": e.operation, "count": int(e.count)}
                ),
            ),
            bus.subscribe(
                RagUpdatedEvent,
                lambda e: self._broadcast_ws(
                    "rag",
                    {
                        "operation": e.operation,
                        "doc_count": int(e.doc_count),
                        "chunk_count": int(e.chunk_count),
                        "path": e.path or "",
                        "error": e.error or "",
                    },
                ),
            ),
            bus.subscribe(
                ReminderTriggeredEvent,
                lambda e: self._broadcast_ws(
                    "reminder", {"alert_id": int(e.alert_id), "kind": e.kind, "title": e.title}
                ),
            ),
            bus.subscribe(
                PluginsUpdatedEvent,
                lambda e: self._broadcast_ws(
                    "plugins", {"operation": e.operation, "plugin_id": e.plugin_id or ""}
                ),
            ),
            bus.subscribe(
                MCPUpdatedEvent,
                lambda e: self._broadcast_ws(
                    "mcp", {"operation": e.operation, "server_id": e.server_id or ""}
                ),
            ),
            bus.subscribe(
                ConnectorsUpdatedEvent,
                lambda e: self._broadcast_ws(
                    "connectors", {"operation": e.operation, "connector_id": e.connector_id or ""}
                ),
            ),
            bus.subscribe(
                WorkflowUpdatedEvent,
                lambda e: self._broadcast_ws(
                    "workflows", {"operation": e.operation, "workflow_id": e.workflow_id or ""}
                ),
            ),
            bus.subscribe(
                WorkflowTriggeredEvent,
                lambda e: self._broadcast_ws(
                    "workflow_triggered",
                    {
                        "workflow_id": e.workflow_id,
                        "workflow_name": e.workflow_name,
                        "status": e.status,
                        "summary": e.summary,
                    },
                ),
            ),
        ]

    async def _telemetry_loop(self) -> None:
        interval = float(self._mgr.settings.web.telemetry_interval_seconds)
        while self._running:
            await asyncio.sleep(interval)
            if not self._running:
                break
            if not self._ws_clients:
                continue
            try:
                data = await asyncio.to_thread(collect_telemetry_sync, self._mgr)
                await self._broadcast_ws("telemetry", data)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("web_telemetry_tick_failed", error=str(exc))

    def record_ttfa_ms(self, ttfa_ms: int) -> None:
        """Update cached TTFA reading surfaced in live header."""
        self._last_ttfa_ms = int(ttfa_ms)
        if self._ws_clients or self._local_listeners:
            with contextlib.suppress(RuntimeError):
                asyncio.get_running_loop().create_task(
                    self._broadcast_ws("ttfa", {"ttfa_ms": self._last_ttfa_ms})
                )

    def subscribe_events_only(self) -> None:
        """Enable EventBus state tracking without opening a TCP listener (ASGI CLI mode)."""
        if not self._subscriptions:
            self._subscribe_events()

    def unsubscribe_events_only(self) -> None:
        """Detach EventBus subscriptions enabled by `subscribe_events_only`."""
        for sub in self._subscriptions:
            sub.unsubscribe()
        self._subscriptions.clear()

    async def start(self) -> None:
        """Start embedded Uvicorn HTTP+WebSocket server on 127.0.0.1 cleanly."""
        if self._running:
            return
        self._running = True
        self.subscribe_events_only()

        host = self._mgr.settings.web.host
        preferred_port = int(self._mgr.settings.web.port)
        sock, bound_port = _bind_loopback_socket(host, preferred_port)
        self._socket = sock
        self._port = bound_port

        cfg = uvicorn.Config(
            app=self._app,
            host=host,
            port=bound_port,
            log_level="warning",
            access_log=False,
            ws="websockets-sansio",
        )
        server = _NoSignalUvicornServer(cfg)
        self._server = server
        self._serve_task = asyncio.create_task(server.serve(sockets=[sock]))
        self._telemetry_task = asyncio.create_task(self._telemetry_loop())
        if self._record_runtime_file:
            with contextlib.suppress(Exception):
                write_runtime_session(
                    self._mgr.settings.data_path,
                    base_url=self.base_url,
                    launch_token=self._auth.launch_token,
                    pid=os.getpid(),
                )
        logger.info("web_control_server_started", url=self.base_url)

    async def stop(self) -> None:
        """Stop Uvicorn server, close active WebSockets, and unbind loopback socket."""
        self._running = False
        self.unsubscribe_events_only()

        if self._record_runtime_file:
            with contextlib.suppress(Exception):
                clear_runtime_session(
                    self._mgr.settings.data_path,
                    expected_token=self._auth.launch_token,
                    pid=os.getpid(),
                )

        if self._telemetry_task is not None:
            self._telemetry_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._telemetry_task
            self._telemetry_task = None

        for ws in list(self._ws_clients):
            with contextlib.suppress(Exception):
                await ws.close()
        self._ws_clients.clear()

        if self._server is not None:
            self._server.should_exit = True
        if self._serve_task is not None:
            try:
                await asyncio.wait_for(self._serve_task, timeout=2.0)
            except (TimeoutError, asyncio.CancelledError, Exception):
                self._serve_task.cancel()
                with contextlib.suppress(Exception):
                    await self._serve_task
            self._serve_task = None

        if self._socket is not None:
            with contextlib.suppress(OSError):
                self._socket.close()
            self._socket = None
        self._server = None
        self._port = 0


__all__ = ["STATIC_DIR", "WebControlServer"]
