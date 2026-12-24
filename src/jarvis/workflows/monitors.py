"""Privacy-guarded local OS event observers (battery/CPU, clipboard, window, safe files)."""

from __future__ import annotations

import asyncio
import contextlib
import fnmatch
import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from jarvis.config.logging_setup import get_logger
from jarvis.security.path_guard import PathGuard
from jarvis.tools.builtin.files_clipboard import WindowsClipboardBackend
from jarvis.tools.builtin.screen_vision import WindowsScreenCaptureBackend, is_sensitive_window
from jarvis.tools.builtin.system_control import WindowsSystemBackend
from jarvis.tools.builtin.web_tools import sanitize_bounded_text
from jarvis.workflows.config import WorkflowDefinition, WorkflowEventKind

logger = get_logger("jarvis.workflows.monitors")


@dataclass(frozen=True)
class ObservedEvent:
    """Single detected local OS event triggering matching workflows."""

    workflow_id: str
    event_kind: WorkflowEventKind
    payload: dict[str, Any]


class MonitorBackend(Protocol):
    """Injectable OS sampling interface for deterministic local monitor tests."""

    def read_telemetry(self) -> dict[str, Any]: ...

    def read_clipboard(self) -> str | None: ...

    def read_foreground_window(self) -> tuple[str, str] | None: ...


class WindowsMonitorBackend:
    """Reuses JARVIS built-in Windows telemetry, clipboard, and foreground window backends."""

    def __init__(self, *, workspace_root: Path | None = None) -> None:
        self._sys = WindowsSystemBackend(workspace_root=workspace_root)
        self._clip = WindowsClipboardBackend()
        self._screen = WindowsScreenCaptureBackend()

    def read_telemetry(self) -> dict[str, Any]:
        return self._sys.get_system_status()

    def read_clipboard(self) -> str | None:
        with contextlib.suppress(Exception):
            return self._clip.read_text()
        return None

    def read_foreground_window(self) -> tuple[str, str] | None:
        with contextlib.suppress(Exception):
            fg = self._screen.get_foreground_window()
            if fg is not None:
                return (fg.title, fg.process_name)
        return None


class LocalEventMonitor:
    """Edge-triggered observer for OS telemetry, clipboard, focus, and safe folders."""

    def __init__(
        self,
        *,
        path_guard: PathGuard,
        blocked_window_patterns: Sequence[str],
        backend: MonitorBackend | None = None,
    ) -> None:
        self._path_guard = path_guard
        self._blocked_patterns = list(blocked_window_patterns)
        self._backend = backend or WindowsMonitorBackend()

        # Edge-trigger baselines so thresholds/clipboard/folders do not fire on startup.
        self._battery_triggered: dict[str, bool] = {}
        self._plugged_prev: bool | None = None
        self._cpu_triggered: dict[str, bool] = {}
        self._ram_triggered: dict[str, bool] = {}
        self._clipboard_hash: str | None = None
        self._window_key: str | None = None
        self._dir_snapshots: dict[str, dict[str, tuple[int, int]]] = {}
        self._warned_watch_paths: set[str] = set()

    def clear_workflow_state(self, workflow_id: str) -> None:
        """Drop per-workflow cached baselines when edited or removed."""
        self._battery_triggered.pop(workflow_id, None)
        self._cpu_triggered.pop(workflow_id, None)
        self._ram_triggered.pop(workflow_id, None)
        self._dir_snapshots.pop(workflow_id, None)

    async def poll(self, workflows: Sequence[WorkflowDefinition]) -> list[ObservedEvent]:
        """Run one poll cycle across all enabled event-triggered workflows."""
        active = [wf for wf in workflows if wf.enabled and wf.trigger.type == "event"]
        if not active:
            return []

        events: list[ObservedEvent] = []
        kinds = {wf.trigger.event_kind for wf in active}

        need_fg = bool(kinds & {"clipboard_changed", "window_focused"})
        sensitive_reason: str | None = None
        fg: tuple[str, str] | None = None
        if need_fg:
            fg = await asyncio.to_thread(self._backend.read_foreground_window)
            if fg is not None:
                sensitive_reason = is_sensitive_window(fg[0], fg[1], self._blocked_patterns)

        need_tel = bool(kinds & {"battery_below", "battery_plugged_in", "cpu_above", "ram_above"})
        telemetry: dict[str, Any] = {}
        if need_tel:
            with contextlib.suppress(Exception):
                telemetry = await asyncio.to_thread(self._backend.read_telemetry)

        # 1. Telemetry thresholds (battery, plugged-in, CPU, RAM)
        if telemetry:
            batt = telemetry.get("battery") or {}
            has_batt = bool(batt.get("has_battery", False))
            batt_pct = float(batt.get("percent", 100.0))
            plugged = bool(batt.get("plugged_in", True))
            cpu_pct = float(telemetry.get("cpu_percent", 0.0))
            ram_pct = float(telemetry.get("ram_percent", 0.0))

            plugged_flipped_on = self._plugged_prev is False and plugged is True
            if has_batt:
                self._plugged_prev = plugged

            for wf in active:
                ek = wf.trigger.event_kind
                if ek == "battery_below" and has_batt:
                    thresh = float(
                        wf.trigger.threshold if wf.trigger.threshold is not None else 20.0
                    )
                    condition_now = (not plugged) and (batt_pct <= thresh)
                    was = self._battery_triggered.get(wf.id, False)
                    if condition_now and not was:
                        self._battery_triggered[wf.id] = True
                        events.append(
                            ObservedEvent(
                                workflow_id=wf.id,
                                event_kind="battery_below",
                                payload={"percent": int(round(batt_pct)), "plugged_in": plugged},
                            )
                        )
                    elif not condition_now:
                        self._battery_triggered[wf.id] = False
                elif ek == "battery_plugged_in" and has_batt and plugged_flipped_on:
                    events.append(
                        ObservedEvent(
                            workflow_id=wf.id,
                            event_kind="battery_plugged_in",
                            payload={"percent": int(round(batt_pct)), "plugged_in": True},
                        )
                    )
                elif ek == "cpu_above":
                    thresh = float(
                        wf.trigger.threshold if wf.trigger.threshold is not None else 90.0
                    )
                    condition_now = cpu_pct >= thresh
                    was = self._cpu_triggered.get(wf.id, False)
                    if condition_now and not was:
                        self._cpu_triggered[wf.id] = True
                        events.append(
                            ObservedEvent(
                                workflow_id=wf.id,
                                event_kind="cpu_above",
                                payload={"cpu_percent": round(cpu_pct, 1), "threshold": thresh},
                            )
                        )
                    elif not condition_now:
                        self._cpu_triggered[wf.id] = False
                elif ek == "ram_above":
                    thresh = float(
                        wf.trigger.threshold if wf.trigger.threshold is not None else 90.0
                    )
                    condition_now = ram_pct >= thresh
                    was = self._ram_triggered.get(wf.id, False)
                    if condition_now and not was:
                        self._ram_triggered[wf.id] = True
                        events.append(
                            ObservedEvent(
                                workflow_id=wf.id,
                                event_kind="ram_above",
                                payload={"ram_percent": round(ram_pct, 1), "threshold": thresh},
                            )
                        )
                    elif not condition_now:
                        self._ram_triggered[wf.id] = False

        # 2. Clipboard changes (strictly skipped when foreground window matches sensitive blocklist)
        if "clipboard_changed" in kinds and sensitive_reason is None:
            clip_txt = await asyncio.to_thread(self._backend.read_clipboard)
            if clip_txt is not None:
                clean_clip = clip_txt.strip()
                digest = hashlib.sha256(clean_clip.encode("utf-8", errors="replace")).hexdigest()
                if self._clipboard_hash is None:
                    self._clipboard_hash = digest
                elif digest != self._clipboard_hash:
                    self._clipboard_hash = digest
                    if clean_clip:
                        clip_payload = {
                            "length": len(clean_clip),
                            "preview": sanitize_bounded_text(clean_clip, max_len=120),
                            "sha256_prefix": digest[:12],
                        }
                        for wf in active:
                            if wf.trigger.event_kind == "clipboard_changed":
                                events.append(
                                    ObservedEvent(
                                        workflow_id=wf.id,
                                        event_kind="clipboard_changed",
                                        payload=clip_payload,
                                    )
                                )

        # 3. Foreground window focus changes (strictly suppressed on sensitive windows)
        if "window_focused" in kinds and fg is not None and sensitive_reason is None:
            title, proc = fg
            win_key = f"{proc.lower()}::{title}"
            if self._window_key is None:
                self._window_key = win_key
            elif win_key != self._window_key:
                self._window_key = win_key
                safe_title = sanitize_bounded_text(title, max_len=200)
                safe_proc = sanitize_bounded_text(proc, max_len=100)
                for wf in active:
                    if wf.trigger.event_kind != "window_focused":
                        continue
                    pat = (wf.trigger.window_pattern or "").strip().lower()
                    if pat and pat not in safe_title.lower() and pat not in safe_proc.lower():
                        continue
                    events.append(
                        ObservedEvent(
                            workflow_id=wf.id,
                            event_kind="window_focused",
                            payload={"title": safe_title, "process_name": safe_proc},
                        )
                    )

        # 4. PathGuard-verified folder watchers (file_created / file_modified)
        for wf in active:
            if wf.trigger.event_kind not in {"file_created", "file_modified"}:
                continue
            raw_dir = (wf.trigger.watch_path or "").strip()
            if not raw_dir:
                continue
            check = self._path_guard.check_path(raw_dir)
            if not check.allowed or check.resolved is None:
                if wf.id not in self._warned_watch_paths:
                    self._warned_watch_paths.add(wf.id)
                    logger.warning(
                        "workflow_watch_path_blocked",
                        workflow_id=wf.id,
                        path=raw_dir,
                        reason=check.reason,
                    )
                continue
            target_dir = check.resolved
            if not target_dir.is_dir():
                continue

            current_snap = await asyncio.to_thread(
                self._scan_directory, target_dir, wf.trigger.filename_glob
            )
            prev_snap = self._dir_snapshots.get(wf.id)
            self._dir_snapshots[wf.id] = current_snap
            if prev_snap is None:
                continue

            if wf.trigger.event_kind == "file_created":
                for fname, (mtime_ns, size) in sorted(current_snap.items()):
                    if fname not in prev_snap:
                        events.append(
                            ObservedEvent(
                                workflow_id=wf.id,
                                event_kind="file_created",
                                payload={
                                    "filename": sanitize_bounded_text(fname, max_len=200),
                                    "directory": str(target_dir),
                                    "path": str(target_dir / fname),
                                    "size": size,
                                    "mtime_ns": mtime_ns,
                                },
                            )
                        )
                        break
            else:
                for fname, (mtime_ns, size) in sorted(current_snap.items()):
                    old = prev_snap.get(fname)
                    if old is not None and old != (mtime_ns, size):
                        events.append(
                            ObservedEvent(
                                workflow_id=wf.id,
                                event_kind="file_modified",
                                payload={
                                    "filename": sanitize_bounded_text(fname, max_len=200),
                                    "directory": str(target_dir),
                                    "path": str(target_dir / fname),
                                    "size": size,
                                    "mtime_ns": mtime_ns,
                                },
                            )
                        )
                        break

        return events

    def _scan_directory(self, directory: Path, glob_pat: str | None) -> dict[str, tuple[int, int]]:
        snapshot: dict[str, tuple[int, int]] = {}
        count = 0
        with contextlib.suppress(OSError), os.scandir(directory) as it:
            for entry in it:
                if count >= 500:
                    break
                if entry.name.startswith("."):
                    continue
                if glob_pat and not fnmatch.fnmatch(entry.name.lower(), glob_pat.lower()):
                    continue
                with contextlib.suppress(OSError):
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    check = self._path_guard.check_path(entry.path)
                    if not check.allowed:
                        continue
                    st = entry.stat(follow_symlinks=False)
                    snapshot[entry.name] = (int(st.st_mtime_ns), int(st.st_size))
                    count += 1
        return snapshot


__all__ = ["LocalEventMonitor", "MonitorBackend", "ObservedEvent", "WindowsMonitorBackend"]
