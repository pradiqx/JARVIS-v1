"""Live PC control deck API: volume, brightness, WinRT media, windows, & Browser CDP."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from jarvis.config.logging_setup import redact_text
from jarvis.tools.base import ToolCallPayload
from jarvis.tools.builtin.apps_launcher import WindowsAppLauncherBackend
from jarvis.tools.builtin.desktop_bridges import WindowsMediaBackend
from jarvis.tools.builtin.files_clipboard import (
    _EXTENSION_CATEGORIES,
    WindowsClipboardBackend,
    _is_protected_entry,
)
from jarvis.tools.builtin.system_control import WindowsSystemBackend

if TYPE_CHECKING:
    from jarvis.web.server import WebControlServer


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def build_pc_routes(panel: WebControlServer) -> list[Route]:
    """Build REST endpoints for interactive Volume, Brightness, Media, Windows & CDP tabs."""
    mgr = panel.session_manager
    sys_backend = WindowsSystemBackend(workspace_root=mgr.settings.jarvis_home)
    media_backend = WindowsMediaBackend(timeout_seconds=3.0)
    app_backend = WindowsAppLauncherBackend()

    def _collect_pc_status_sync() -> dict[str, Any]:
        vol_level: int | None = None
        vol_muted = False
        vol_err = ""
        try:
            vol_level, vol_muted = sys_backend.get_volume()
        except Exception as exc:
            vol_err = str(exc)

        bright_level: int | None = None
        bright_err = ""
        try:
            bright_level = sys_backend.get_brightness()
        except Exception as exc:
            bright_err = str(exc)

        media_info: dict[str, Any] = {"has_session": False, "playback_status": "None"}
        with contextlib.suppress(Exception):
            media_info = media_backend.get_status().to_dict()

        windows: list[dict[str, Any]] = []
        with contextlib.suppress(Exception):
            raw_wins = app_backend.list_running_windows()
            windows = [
                {
                    "hwnd": w.hwnd,
                    "pid": w.pid,
                    "process_name": w.process_name,
                    "title": w.title,
                }
                for w in raw_wins[:40]
            ]

        cdp_status = mgr.browser_manager.status()
        cdp_tabs = mgr.browser_manager.list_tabs() if cdp_status.get("connected") else []

        return {
            "volume": {"level": vol_level, "muted": vol_muted, "error": vol_err},
            "brightness": {"level": bright_level, "error": bright_err},
            "media": media_info,
            "windows": windows,
            "browser_cdp": {**cdp_status, "tabs": cdp_tabs},
        }

    async def get_pc_status(_request: Request) -> Response:
        data = await asyncio.to_thread(_collect_pc_status_sync)
        return JSONResponse(data)

    async def set_volume(request: Request) -> Response:
        body = await _json_body(request)
        try:
            if "muted" in body and "level" not in body:
                level, muted = await asyncio.to_thread(sys_backend.set_mute, bool(body["muted"]))
            elif "level" in body:
                level, muted = await asyncio.to_thread(sys_backend.set_volume, int(body["level"]))
                if "muted" in body:
                    level, muted = await asyncio.to_thread(
                        sys_backend.set_mute, bool(body["muted"])
                    )
            else:
                return JSONResponse({"error": "Provide 'level' or 'muted'."}, status_code=400)
            return JSONResponse({"level": level, "muted": muted})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def set_brightness(request: Request) -> Response:
        body = await _json_body(request)
        if "level" not in body:
            return JSONResponse({"error": "Provide brightness 'level' (0..100)."}, status_code=400)
        try:
            level = await asyncio.to_thread(sys_backend.set_brightness, int(body["level"]))
            return JSONResponse({"level": level})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def control_media(request: Request) -> Response:
        body = await _json_body(request)
        action = str(body.get("action") or "play_pause").strip().lower()
        if action not in {"play", "pause", "play_pause", "next", "previous", "stop"}:
            return JSONResponse({"error": f"Invalid media action '{action}'."}, status_code=400)
        try:
            method = await asyncio.to_thread(media_backend.transport, action)  # type: ignore[arg-type]
            status = await asyncio.to_thread(media_backend.get_status)
            return JSONResponse({"action": action, "method": method, "media": status.to_dict()})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def focus_window_route(request: Request) -> Response:
        body = await _json_body(request)
        try:
            hwnd = int(body.get("hwnd") or 0)
        except (TypeError, ValueError):
            hwnd = 0
        if hwnd <= 0:
            return JSONResponse({"error": "Provide valid integer hwnd."}, status_code=400)
        ok = await asyncio.to_thread(app_backend.focus_window, hwnd)
        return JSONResponse({"focused": ok, "hwnd": hwnd})

    async def close_window_route(request: Request) -> Response:
        """Close app cleanly via ToolExecutor -> SecurityPolicy -> Tier-2 Confirmation."""
        body = await _json_body(request)
        target = str(body.get("target") or "").strip()
        if not target:
            return JSONResponse(
                {"error": "Provide window target app name or title."}, status_code=400
            )
        call = ToolCallPayload(
            call_id=f"pc-{uuid4().hex[:10]}",
            name="close_app",
            args={"app_name": target},
        )
        res = await mgr.tool_executor.execute_batch([call])
        payload = res[0].response if res else {"error": "No response."}
        return JSONResponse({"target": target, "response": payload})

    async def control_browser(request: Request) -> Response:
        body = await _json_body(request)
        action = str(body.get("action") or "status").strip().lower()
        bm = mgr.browser_manager
        try:
            if action == "new_tab":
                res = await bm.new_tab(str(body.get("url") or "about:blank"))
                return JSONResponse(res)
            if action == "navigate":
                res = await bm.navigate(
                    str(body.get("url") or ""),
                    target_id=str(body.get("target_id") or "").strip() or None,
                )
                return JSONResponse(res)
            if action == "switch_tab":
                res = await bm.switch_tab(str(body.get("target_id") or ""))
                return JSONResponse(res)
            if action == "close_tab":
                res = await bm.close_tab(str(body.get("target_id") or ""))
                return JSONResponse(res)
            status = bm.status()
            tabs = bm.list_tabs() if status.get("connected") else []
            return JSONResponse({**status, "tabs": tabs})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    def _list_start_apps_sync() -> list[dict[str, str]]:
        mapping = app_backend._scan_start_menu()
        items = [{"id": k, "name": k.title(), "path": str(p)} for k, p in sorted(mapping.items())]
        return items[:120]

    async def list_pc_apps(_request: Request) -> Response:
        apps = await asyncio.to_thread(_list_start_apps_sync)
        return JSONResponse({"apps": apps})

    async def launch_pc_app(request: Request) -> Response:
        body = await _json_body(request)
        app_name = str(body.get("app_name") or body.get("target") or "").strip()
        if not app_name:
            return JSONResponse({"error": "Provide 'app_name' to launch."}, status_code=400)
        call = ToolCallPayload(
            call_id=f"pc-{uuid4().hex[:10]}",
            name="open_app",
            args={"app_name": app_name},
        )
        res = await mgr.tool_executor.execute_batch([call])
        payload = res[0].response if res else {"error": "No response."}
        return JSONResponse({"app_name": app_name, "response": payload})

    async def pc_power_action(request: Request) -> Response:
        body = await _json_body(request)
        action = str(body.get("action") or "").strip().lower()
        if action not in {"lock", "sleep", "restart", "shutdown"}:
            return JSONResponse(
                {"error": "Action must be one of lock, sleep, restart, shutdown."},
                status_code=400,
            )
        try:
            delay = max(0, min(300, int(body.get("delay_seconds", 0))))
        except (TypeError, ValueError):
            delay = 0
        call = ToolCallPayload(
            call_id=f"pc-{uuid4().hex[:10]}",
            name="power_control",
            args={"action": action, "delay_seconds": delay},
            enforce_tier3=True,
        )
        res = await mgr.tool_executor.execute_batch([call])
        payload = res[0].response if res else {"error": "No response."}
        return JSONResponse({"action": action, "response": payload})

    def _list_files_sync(raw_dir: str) -> tuple[int, dict[str, Any]]:
        roots = [
            str(Path(r).expanduser().resolve(strict=False))
            for r in mgr.policy_engine.get_guardrails()["allowed_roots"]
        ]
        if not raw_dir.strip():
            root_entries = []
            for r in roots:
                rp = Path(r)
                root_entries.append(
                    {
                        "name": rp.name or r,
                        "path": str(rp),
                        "is_dir": True,
                        "size_bytes": 0,
                        "modified_local": "",
                        "category": "Folder",
                        "exists": rp.exists(),
                    }
                )
            return 200, {
                "current_path": "",
                "parent_path": "",
                "roots": roots,
                "entries": root_entries,
            }

        target = Path(raw_dir).expanduser().resolve(strict=False)
        chk = mgr.policy_engine.path_guard.check_path(str(target))
        if not chk.allowed or _is_protected_entry(target):
            return 403, {"error": chk.reason or "Protected or outside allowed folders."}
        if not target.exists() or not target.is_dir():
            return 404, {"error": f"Directory not found: {target}"}

        entries: list[dict[str, Any]] = []
        for child in sorted(
            target.iterdir(),
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )[:250]:
            if _is_protected_entry(child):
                continue
            c_check = mgr.policy_engine.path_guard.check_path(str(child))
            if not c_check.allowed:
                continue
            is_dir = child.is_dir()
            size = 0
            mtime = ""
            with contextlib.suppress(OSError):
                st = child.stat()
                if not is_dir:
                    size = int(st.st_size)
                mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
            cat = "Folder" if is_dir else _EXTENSION_CATEGORIES.get(child.suffix.lower(), "File")
            entries.append(
                {
                    "name": child.name,
                    "path": str(child),
                    "is_dir": is_dir,
                    "size_bytes": size,
                    "modified_local": mtime,
                    "category": cat,
                }
            )
        parent = str(target.parent) if target.parent != target else ""
        if parent:
            p_chk = mgr.policy_engine.path_guard.check_path(parent)
            if not p_chk.allowed:
                parent = ""
        return 200, {
            "current_path": str(target),
            "parent_path": parent,
            "roots": roots,
            "entries": entries,
        }

    async def list_pc_files(request: Request) -> Response:
        raw_path = request.query_params.get("path", "")
        code, payload = await asyncio.to_thread(_list_files_sync, raw_path)
        return JSONResponse(payload, status_code=code)

    def _read_file_sync(raw_file: str) -> tuple[int, dict[str, Any]]:
        if not raw_file.strip():
            return 400, {"error": "Provide 'path'."}
        target = Path(raw_file).expanduser().resolve(strict=False)
        chk = mgr.policy_engine.path_guard.check_path(str(target))
        if not chk.allowed or _is_protected_entry(target):
            return 403, {"error": chk.reason or "Protected or outside allowed folders."}
        if not target.exists() or not target.is_file():
            return 404, {"error": "File not found."}
        if target.stat().st_size > 512 * 1024:
            return 400, {"error": "Preview limited to files <= 512 KB."}
        raw_bytes = target.read_bytes()
        if b"\x00" in raw_bytes[:1024]:
            return 400, {"error": "Binary file preview is not supported."}
        text = raw_bytes[:32768].decode("utf-8", errors="replace")
        return 200, {
            "path": str(target),
            "name": target.name,
            "content": redact_text(text),
            "truncated": len(raw_bytes) > 32768,
        }

    async def read_pc_file(request: Request) -> Response:
        raw_path = request.query_params.get("path", "")
        code, payload = await asyncio.to_thread(_read_file_sync, raw_path)
        return JSONResponse(payload, status_code=code)

    async def delete_pc_file(request: Request) -> Response:
        body = await _json_body(request)
        path = str(body.get("path") or "").strip()
        if not path:
            return JSONResponse(
                {"error": "Provide 'path' to move to Recycle Bin."}, status_code=400
            )
        call = ToolCallPayload(
            call_id=f"pc-{uuid4().hex[:10]}",
            name="delete_file",
            args={"path": path},
        )
        res = await mgr.tool_executor.execute_batch([call])
        payload = res[0].response if res else {"error": "No response."}
        return JSONResponse({"path": path, "response": payload})

    async def pc_clipboard_route(request: Request) -> Response:
        if request.method == "GET":
            try:
                text = await asyncio.to_thread(lambda: WindowsClipboardBackend().read_text())
                return JSONResponse(
                    {
                        "text": redact_text(text[:8192]),
                        "length": len(text),
                        "truncated": len(text) > 8192,
                    }
                )
            except Exception as exc:
                return JSONResponse({"text": "", "length": 0, "error": str(exc)})
        body = await _json_body(request)
        text = str(body.get("text") or "")
        call = ToolCallPayload(
            call_id=f"pc-{uuid4().hex[:10]}",
            name="clipboard",
            args={"action": "write", "text": text},
        )
        res = await mgr.tool_executor.execute_batch([call])
        payload = res[0].response if res else {"error": "No response."}
        return JSONResponse({"response": payload})

    return [
        Route("/api/pc/status", get_pc_status, methods=["GET"]),
        Route("/api/pc/volume", set_volume, methods=["POST"]),
        Route("/api/pc/brightness", set_brightness, methods=["POST"]),
        Route("/api/pc/media", control_media, methods=["POST"]),
        Route("/api/pc/windows/focus", focus_window_route, methods=["POST"]),
        Route("/api/pc/windows/close", close_window_route, methods=["POST"]),
        Route("/api/pc/browser", control_browser, methods=["POST"]),
        Route("/api/pc/apps", list_pc_apps, methods=["GET"]),
        Route("/api/pc/apps/launch", launch_pc_app, methods=["POST"]),
        Route("/api/pc/power", pc_power_action, methods=["POST"]),
        Route("/api/pc/files", list_pc_files, methods=["GET"]),
        Route("/api/pc/files/read", read_pc_file, methods=["GET"]),
        Route("/api/pc/files/delete", delete_pc_file, methods=["POST"]),
        Route("/api/pc/clipboard", pc_clipboard_route, methods=["GET", "POST"]),
    ]


__all__ = ["build_pc_routes"]
