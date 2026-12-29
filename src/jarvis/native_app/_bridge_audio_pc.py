"""Audio, voice, PC automation, files, vision, and browser slots for NativeBridge."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6 import QtCore, QtWidgets

from jarvis.config.settings import save_user_settings
from jarvis.native_app._collectors import (
    collect_audio_devices,
    collect_running_windows_sync,
    collect_start_menu_apps_sync,
    collect_voices_sync,
    list_folder_entries_sync,
)
from jarvis.tools.builtin.desktop_bridges import WindowsMediaBackend
from jarvis.tools.builtin.system_control import WindowsSystemBackend

if TYPE_CHECKING:
    from jarvis.brain.session_manager import SessionManager


class _BridgeAudioPcMixin:
    """Tab 1 (Audio & Voice) and Tab 2 (PC, Files, Vision & Browser) QML slots."""

    # ------------------------------------------------------------------
    # Tab 1: Audio & Voice Slots
    # ------------------------------------------------------------------

    @QtCore.Slot()
    def refreshAudioDevices(self: Any) -> None:
        def _load() -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]:
            return collect_audio_devices(self._settings)

        async def _op(
            _mgr: SessionManager,
        ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]:
            return await asyncio.to_thread(_load)

        def _apply(res: tuple[list[dict[str, Any]], list[dict[str, Any]], str, str]) -> None:
            inputs, outputs, in_lbl, out_lbl = res
            self._audio_inputs_model.set_items(inputs)
            self._audio_outputs_model.set_items(outputs)
            self._input_device_name = in_lbl
            self._output_device_name = out_lbl
            self.settingsChanged.emit()

        if self._manager is not None and self._loop is not None:
            self._run_bg(
                _op, on_success=_apply, error_prefix="Audio refresh failed", track_busy=False
            )
        else:
            _apply(_load())

    @QtCore.Slot(str, str)
    def selectAudioDevice(self: Any, kind: str, device_key: str) -> None:
        clean = device_key.strip()
        dev_val: int | str | None = None
        if clean:
            dev_val = int(clean) if clean.lstrip("-").isdigit() else clean

        async def _op(mgr: SessionManager) -> None:
            if kind == "input":
                mgr.settings.audio.input_device = dev_val
                await mgr.switch_audio_devices(input_device=dev_val)
            else:
                mgr.settings.audio.output_device = dev_val
                await mgr.switch_audio_devices(output_device=dev_val)
            save_user_settings(mgr.settings)

        def _ok(_res: Any) -> None:
            self.refreshAudioDevices()
            self._set_banner(f"Updated {kind} audio device.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Audio switch failed")

    @QtCore.Slot(str, str)
    def searchVoices(self: Any, query: str, language_filter: str) -> None:
        self._voice_fetch_status = "Searching Gemini Live voices..."
        self.voiceStatusChanged.emit()

        async def _op(mgr: SessionManager) -> list[dict[str, Any]]:
            return await asyncio.to_thread(
                collect_voices_sync,
                mgr.settings,
                query=query,
                language_filter=language_filter,
            )

        def _ok(rows: list[dict[str, Any]]) -> None:
            self._voices_model.set_items(rows)
            self._voice_fetch_status = f"Showing {len(rows)} preset voice(s)."
            self.voiceStatusChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Voice lookup failed")

    @QtCore.Slot(str)
    def selectVoice(self: Any, voice_id: str) -> None:
        vid = voice_id.strip()
        if not vid:
            return

        async def _op(mgr: SessionManager) -> None:
            mgr.settings.brain.voice_name = vid
            save_user_settings(mgr.settings)
            await mgr.reconnect_with_updated_config()

        def _ok(_res: Any) -> None:
            rows = list(self._voices_model.items())
            for r in rows:
                r["selected"] = r.get("voiceId") == vid
            self._voices_model.set_items(rows)
            self.settingsChanged.emit()
            self._set_banner(f"Voice updated to {vid}.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Voice update failed")

    @QtCore.Slot(str)
    def setLanguageMode(self: Any, mode: str) -> None:
        if mode not in {"adaptive", "english", "tamil"}:
            return

        async def _op(mgr: SessionManager) -> None:
            await mgr.update_language_mode(mode)
            save_user_settings(mgr.settings)

        def _ok(_res: Any) -> None:
            self.settingsChanged.emit()
            self._set_banner(f"Language set to {mode.title()}.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Language change failed")

    @QtCore.Slot(str)
    def setPersonaRegister(self: Any, register: str) -> None:
        if register not in {"respectful_tanglish", "casual_buddy", "formal_butler"}:
            return

        async def _op(mgr: SessionManager) -> None:
            mgr.settings.brain.persona_register = register  # type: ignore[assignment]
            save_user_settings(mgr.settings)
            await mgr.reconnect_with_updated_config()

        def _ok(_res: Any) -> None:
            self.settingsChanged.emit()
            self._set_banner("Assistant speaking style saved.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Speaking style update failed")

    @QtCore.Slot(str)
    def setListeningEnvironment(self: Any, env_mode: str) -> None:
        mapping = {
            "headphones": "full_duplex",
            "balanced": "adaptive_vad",
            "speaker": "half_duplex",
        }
        target = mapping.get(env_mode, env_mode)
        if target not in {"full_duplex", "adaptive_vad", "half_duplex"}:
            return

        async def _op(mgr: SessionManager) -> None:
            mgr.settings.audio.echo_guard_mode = target  # type: ignore[assignment]
            mgr.echo_guard.mode = target  # type: ignore[assignment]
            save_user_settings(mgr.settings)

        def _ok(_res: Any) -> None:
            self.settingsChanged.emit()
            self._set_banner("Listening environment updated.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Echo guard update failed")

    @QtCore.Slot(float, int, float, int, str, bool, bool, bool, str, str)
    def saveAudioVoiceSettings(
        self: Any,
        vad_threshold: float,
        vad_silence_ms: int,
        wake_threshold: float,
        warm_standby_seconds: int,
        thinking_level: str,
        start_sleeping: bool,
        google_search: bool,
        toasts: bool,
        default_location: str,
        hotkey: str,
    ) -> None:
        async def _op(mgr: SessionManager) -> None:
            s = mgr.settings
            s.audio.vad_threshold = max(0.05, min(0.95, float(vad_threshold)))
            s.audio.vad_silence_ms = max(150, min(3000, int(vad_silence_ms)))
            s.lifecycle.wake_word_threshold = max(0.1, min(0.99, float(wake_threshold)))
            s.lifecycle.warm_standby_idle_seconds = max(15, min(115, int(warm_standby_seconds)))
            if thinking_level in {"minimal", "low", "medium", "high"}:
                s.brain.thinking_level = thinking_level  # type: ignore[assignment]
            s.lifecycle.start_sleeping = bool(start_sleeping)
            s.brain.enable_google_search = bool(google_search)
            s.tools.enable_windows_toasts = bool(toasts)
            s.tools.default_location = default_location.strip() or None
            if hotkey.strip():
                s.gui.hotkey = hotkey.strip()
            save_user_settings(s)
            await mgr.reconnect_with_updated_config()

        def _ok(_res: Any) -> None:
            self.settingsChanged.emit()
            self._set_banner("Audio & voice tuning saved.", "success")

        self._run_bg(_op, on_success=_ok, error_prefix="Failed saving settings")

    @QtCore.Slot()
    def playTestChime(self: Any) -> None:
        mgr = self._manager
        loop = self._loop
        if mgr is None or loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(lambda: mgr._play_chime(587.33, 880.0, holdoff=0.1))
            self._set_banner("Played gentle test chime through selected speaker.", "info")
        except Exception as exc:
            self._set_banner(f"Test chime failed: {exc}", "warn")

    # ------------------------------------------------------------------
    # Tab 2: PC, Files, Vision & Browser Slots
    # ------------------------------------------------------------------

    @QtCore.Slot()
    def refreshPcState(self: Any) -> None:
        def _gather() -> dict[str, Any]:
            sys_b = WindowsSystemBackend()
            med_b = WindowsMediaBackend()
            vol, is_muted = sys_b.get_volume()
            bright = sys_b.get_brightness()
            media = med_b.get_status().to_dict()
            wins = collect_running_windows_sync()
            apps = collect_start_menu_apps_sync()
            folder_path, folder_rows = list_folder_entries_sync(
                self._current_folder, filter_text=self._file_filter
            )
            return {
                "vol": vol,
                "muted": is_muted,
                "bright": bright,
                "media": media,
                "wins": wins,
                "apps": apps,
                "folder": folder_path,
                "folderRows": folder_rows,
            }

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            data = await asyncio.to_thread(_gather)
            tabs = await mgr.browser_manager.list_tabs()
            data["tabs"] = tabs
            data["browserStatus"] = mgr.browser_manager.status()
            data["visionStats"] = mgr.vision_controller.stats
            return data

        def _apply(d: dict[str, Any]) -> None:
            self._system_volume = int(d["vol"])
            self._system_muted = bool(d["muted"])
            self._screen_brightness = int(d["bright"])
            m = d["media"]
            self._media_title = str(m.get("title") or "")
            self._media_artist = str(m.get("artist") or "")
            self._media_status = str(m.get("playback_status") or m.get("status") or "")
            self._media_app = str(m.get("app_name") or m.get("source_app") or "")
            self._windows_model.set_items(d["wins"])
            self._apps_model.set_items(d["apps"])
            self._current_folder = d["folder"]
            self._files_model.set_items(d["folderRows"])

            tabs = d.get("tabs") or []
            self._browser_tabs_model.set_items(
                [
                    {
                        "targetId": str(t.get("id") or t.get("target_id") or ""),
                        "title": str(t.get("title") or "(Untitled)"),
                        "url": str(t.get("url") or ""),
                        "isActive": bool(t.get("active", False)),
                    }
                    for t in tabs
                ]
            )
            st = d.get("browserStatus") or {}
            running = bool(st.get("running", False))
            self._browser_status_text = (
                f"Connected ({len(tabs)} open tab(s))"
                if running
                else "Browser not connected — open a URL to start or attach."
            )
            vs = d.get("visionStats") or {}
            self._vision_frames_sent = int(vs.get("frames_sent", 0) or 0)
            self._vision_target = str(vs.get("target", self._vision_target))
            self.pcChanged.emit()
            self.filesChanged.emit()
            self.browserChanged.emit()
            self.visionChanged.emit()

        if self._manager is not None and self._loop is not None:
            self._run_bg(_op, on_success=_apply, error_prefix="PC refresh failed", track_busy=False)
        else:
            d = _gather()
            d["tabs"] = []
            d["browserStatus"] = {}
            d["visionStats"] = {}
            _apply(d)

    @QtCore.Slot(int)
    def setSystemVolume(self: Any, level: int) -> None:
        lvl = max(0, min(100, int(level)))

        async def _op(_mgr: SessionManager) -> tuple[int, bool]:
            return await asyncio.to_thread(WindowsSystemBackend().set_volume, lvl)

        def _ok(res: tuple[int, bool]) -> None:
            self._system_volume, self._system_muted = int(res[0]), bool(res[1])
            self.pcChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Volume change failed", track_busy=False)

    @QtCore.Slot()
    def toggleSystemMute(self: Any) -> None:
        target = not self._system_muted

        async def _op(_mgr: SessionManager) -> tuple[int, bool]:
            return await asyncio.to_thread(WindowsSystemBackend().set_mute, target)

        def _ok(res: tuple[int, bool]) -> None:
            self._system_volume, self._system_muted = int(res[0]), bool(res[1])
            self.pcChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="System mute failed", track_busy=False)

    @QtCore.Slot(int)
    def setScreenBrightness(self: Any, level: int) -> None:
        lvl = max(0, min(100, int(level)))

        async def _op(_mgr: SessionManager) -> int:
            return await asyncio.to_thread(WindowsSystemBackend().set_brightness, lvl)

        def _ok(res: int) -> None:
            self._screen_brightness = int(res)
            self.pcChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Brightness change failed", track_busy=False)

    @QtCore.Slot(str)
    def mediaTransport(self: Any, action: str) -> None:
        if action not in {"play", "pause", "play_pause", "next", "previous", "stop"}:
            return

        async def _op(_mgr: SessionManager) -> dict[str, Any]:
            def _do() -> dict[str, Any]:
                b = WindowsMediaBackend()
                b.transport(action)  # type: ignore[arg-type]
                return b.get_status().to_dict()

            return await asyncio.to_thread(_do)

        def _ok(m: dict[str, Any]) -> None:
            self._media_title = str(m.get("title") or "")
            self._media_artist = str(m.get("artist") or "")
            self._media_status = str(m.get("playback_status") or m.get("status") or "")
            self.pcChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Media control failed", track_busy=False)

    @QtCore.Slot(str)
    def triggerPowerAction(self: Any, action: str) -> None:
        if action not in {"lock", "sleep", "shutdown", "restart"}:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "power_control", {"action": action}, enforce_tier3=True
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner(f"Power action '{action}' completed.", "info")
            else:
                self._set_banner(str(res.get("error") or "Power action cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Power action failed")

    @QtCore.Slot(str)
    def setVisionTarget(self: Any, target: str) -> None:
        tgt = target.strip() or "primary"

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            if mgr.vision_controller.enabled:
                return await self._run_tool_on_loop(
                    mgr, "set_screen_vision", {"enabled": True, "target": tgt}
                )
            mgr.settings.vision.default_target = tgt
            save_user_settings(mgr.settings)
            return {"target": tgt}

        def _ok(res: dict[str, Any]) -> None:
            self._vision_target = str(res.get("target", tgt))
            self.visionChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Vision target change failed")

    @QtCore.Slot()
    def captureVisionSnapshot(self: Any) -> None:
        async def _op(mgr: SessionManager) -> tuple[bytes | None, dict[str, Any]]:
            return await mgr.vision_controller.capture_preview_now(
                target_override=self._vision_target or "primary"
            )

        def _ok(res: tuple[bytes | None, dict[str, Any]]) -> None:
            jpg, meta = res
            if jpg:
                b64 = base64.b64encode(jpg).decode("ascii")
                self._vision_preview_url = f"data:image/jpeg;base64,{b64}"
                self._vision_blocked_reason = ""
            else:
                self._vision_blocked_reason = str(
                    meta.get("blocked_reason")
                    or meta.get("error")
                    or "No screen preview available."
                )
            self._vision_frames_sent = int(meta.get("frames_sent", self._vision_frames_sent) or 0)
            self.visionChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Screen capture failed")

    @QtCore.Slot(str)
    def refreshApps(self: Any, query: str) -> None:
        self._apps_model.set_items(collect_start_menu_apps_sync(query))

    @QtCore.Slot(str)
    def refreshWindows(self: Any, query: str) -> None:
        self._windows_model.set_items(collect_running_windows_sync(query))

    @QtCore.Slot(str)
    def launchApp(self: Any, target: str) -> None:
        clean = target.strip()
        if not clean:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, "open_app", {"app_name": clean})

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner(f"Opened {clean}.", "success")
                self.refreshWindows("")
            else:
                self._set_banner(str(res.get("error") or f"Could not open {clean}."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="App launch failed")

    @QtCore.Slot(str)
    def focusWindow(self: Any, title_or_hwnd: str) -> None:
        q = title_or_hwnd.strip()
        if not q:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, "focus_app", {"app_query": q})

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner("Focused window.", "success")
            else:
                self._set_banner(str(res.get("error") or "Focus blocked/failed."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Window focus failed")

    @QtCore.Slot(str)
    def closeWindow(self: Any, title_or_hwnd: str) -> None:
        q = title_or_hwnd.strip()
        if not q:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, "close_app", {"app_query": q})

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner("Window closed.", "success")
                self.refreshWindows("")
            else:
                self._set_banner(str(res.get("error") or "Window close cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Window close failed")

    @QtCore.Slot()
    def refreshBrowserTabs(self: Any) -> None:
        async def _op(mgr: SessionManager) -> tuple[list[dict[str, Any]], dict[str, Any]]:
            return await mgr.browser_manager.list_tabs(), mgr.browser_manager.status()

        def _ok(res: tuple[list[dict[str, Any]], dict[str, Any]]) -> None:
            tabs, st = res
            self._browser_tabs_model.set_items(
                [
                    {
                        "targetId": str(t.get("id") or t.get("target_id") or ""),
                        "title": str(t.get("title") or "(Untitled)"),
                        "url": str(t.get("url") or ""),
                        "isActive": bool(t.get("active", False)),
                    }
                    for t in tabs
                ]
            )
            running = bool(st.get("running", False))
            self._browser_status_text = (
                f"Connected ({len(tabs)} tab(s) active)"
                if running
                else "Browser offline — enter a URL and click Open Tab."
            )
            self.browserChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Browser tab refresh failed")

    @QtCore.Slot(str)
    def browserNewTab(self: Any, url: str) -> None:
        target = url.strip() or "https://www.google.com"

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "browser_tabs", {"action": "new", "url": target}
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self.refreshBrowserTabs()
            else:
                self._set_banner(str(res.get("error") or "Could not open browser tab."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Open browser tab failed")

    @QtCore.Slot(str)
    def browserSwitchTab(self: Any, target_id: str) -> None:
        tid = target_id.strip()
        if not tid:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "browser_tabs", {"action": "switch", "target_id": tid}
            )

        def _ok(_res: dict[str, Any]) -> None:
            self.refreshBrowserTabs()

        self._run_bg(_op, on_success=_ok, error_prefix="Switch tab failed")

    @QtCore.Slot(str)
    def browserCloseTab(self: Any, target_id: str) -> None:
        tid = target_id.strip()
        if not tid:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "browser_tabs", {"action": "close", "target_id": tid}
            )

        def _ok(_res: dict[str, Any]) -> None:
            self.refreshBrowserTabs()

        self._run_bg(_op, on_success=_ok, error_prefix="Close tab failed")

    @QtCore.Slot()
    def browseFolderNative(self: Any) -> None:
        if QtWidgets.QApplication.instance() is None:
            return
        chosen = QtWidgets.QFileDialog.getExistingDirectory(
            None, "Choose Folder", self._current_folder
        )
        if chosen:
            self.openFolder(chosen)

    @QtCore.Slot(str)
    def openFolder(self: Any, folder_path: str) -> None:
        resolved, rows = list_folder_entries_sync(folder_path, filter_text=self._file_filter)
        self._current_folder = resolved
        self._files_model.set_items(rows)
        self.filesChanged.emit()

    @QtCore.Slot()
    def openParentFolder(self: Any) -> None:
        parent = str(Path(self._current_folder).parent)
        self.openFolder(parent)

    @QtCore.Slot(str)
    def filterFolder(self: Any, text: str) -> None:
        self._file_filter = text
        _, rows = list_folder_entries_sync(self._current_folder, filter_text=text)
        self._files_model.set_items(rows)

    @QtCore.Slot(str)
    def selectFile(self: Any, path_str: str) -> None:
        p = Path(path_str)
        if p.is_dir():
            self.openFolder(str(p))
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, "read_text_file", {"path": str(p)})

        def _ok(res: dict[str, Any]) -> None:
            self._selected_file_path = str(p)
            self._selected_file_name = p.name
            if res.get("success", False):
                self._selected_file_content = str(res.get("content") or "")
                lines = res.get("lines_read", "")
                self._selected_file_meta = (
                    f"{lines} line(s) · Editable" if lines != "" else "Text file ready"
                )
            else:
                self._selected_file_content = ""
                self._selected_file_meta = str(res.get("error") or "Protected or unreadable file.")
            self.filesChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="File read failed")

    @QtCore.Slot(str)
    def saveCurrentFileContent(self: Any, new_content: str) -> None:
        if not self._selected_file_path:
            return

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr,
                "write_text_file",
                {"path": self._selected_file_path, "content": new_content, "mode": "overwrite"},
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._selected_file_content = new_content
                self.filesChanged.emit()
                self._set_banner(f"Saved {self._selected_file_name}.", "success")
            else:
                self._set_banner(str(res.get("error") or "File save cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="File save failed")

    @QtCore.Slot()
    def recycleSelectedFile(self: Any) -> None:
        if not self._selected_file_path:
            return
        target = self._selected_file_path

        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, "delete_file", {"path": target})

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._set_banner("Moved item to Windows Recycle Bin.", "success")
                self._selected_file_path = ""
                self._selected_file_name = ""
                self._selected_file_content = ""
                self._selected_file_meta = ""
                self.openFolder(self._current_folder)
            else:
                self._set_banner(str(res.get("error") or "Delete cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Recycle action failed")

    @QtCore.Slot(bool)
    def organizeCurrentFolder(self: Any, dry_run: bool) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(
                mgr, "organize_folder", {"path": self._current_folder, "dry_run": bool(dry_run)}
            )

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                moved = res.get("planned_moves") or res.get("moved") or []
                label = "preview" if dry_run else "applied"
                self._set_banner(f"Folder organize {label}: {len(moved)} file(s).", "success")
                if not dry_run:
                    self.openFolder(self._current_folder)
            else:
                self._set_banner(str(res.get("error") or "Folder organize cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Folder organize failed")

    @QtCore.Slot()
    def readClipboard(self: Any) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, "clipboard", {"action": "read"})

        def _ok(res: dict[str, Any]) -> None:
            self._clipboard_text = str(res.get("text") or "")
            self.filesChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Clipboard read failed", track_busy=False)

    @QtCore.Slot(str)
    def writeClipboard(self: Any, text: str) -> None:
        async def _op(mgr: SessionManager) -> dict[str, Any]:
            return await self._run_tool_on_loop(mgr, "clipboard", {"action": "write", "text": text})

        def _ok(res: dict[str, Any]) -> None:
            if res.get("success", False):
                self._clipboard_text = text
                self.filesChanged.emit()
                self._set_banner("Updated clipboard.", "success")
            else:
                self._set_banner(str(res.get("error") or "Clipboard write cancelled."), "warn")

        self._run_bg(_op, on_success=_ok, error_prefix="Clipboard write failed")
