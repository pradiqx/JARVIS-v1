"""Windows system control tools: stats, volume, brightness, and gated power actions."""

from __future__ import annotations

import asyncio
import ctypes
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, Protocol

import psutil
from pydantic import BaseModel, Field

from jarvis.core.native_accel import rs_module
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, EmptyArgs, ToolResult


class SystemBackend(Protocol):
    """Injectable OS backend for system telemetry, audio, display, and power."""

    def get_system_status(self) -> dict[str, Any]:
        """Collect CPU, memory, disk, battery, and uptime metrics."""

    def get_volume(self) -> tuple[int, bool]:
        """Return (volume_percent 0..100, is_muted)."""

    def set_volume(self, level: int) -> tuple[int, bool]:
        """Set master output volume percent (0..100) and return (level, is_muted)."""

    def set_mute(self, muted: bool) -> tuple[int, bool]:
        """Set master output mute state and return (level, is_muted)."""

    def get_brightness(self) -> int:
        """Return primary display brightness percent (0..100)."""

    def set_brightness(self, level: int) -> int:
        """Set display brightness percent (0..100) and return updated level."""

    def power_action(
        self,
        action: Literal["lock", "sleep", "restart", "shutdown"],
        delay_seconds: int = 0,
    ) -> str:
        """Execute Windows power action and return status summary."""


def _clamp_percent(value: int) -> int:
    return max(0, min(100, int(value)))


def _format_uptime(seconds: float) -> str:
    total = max(0, int(seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)


class WindowsSystemBackend:
    """Native Windows implementation using psutil, pycaw/comtypes, sbc, and Win32 APIs."""

    def __init__(self, workspace_root: Path | None = None) -> None:
        self._workspace_root = workspace_root or Path.cwd()

    def get_system_status(self) -> dict[str, Any]:
        """Collect live CPU, RAM, disk, battery, and uptime telemetry."""
        anchors: list[str] = []
        seen_anchors: set[str] = set()
        for candidate in (self._workspace_root, Path("C:/")):
            anchor = candidate.anchor or str(candidate)
            key = anchor.upper()
            if key in seen_anchors:
                continue
            seen_anchors.add(key)
            anchors.append(anchor)

        rs = rs_module()
        if rs is not None and anchors:
            try:
                snap = rs.get_system_status_fast(anchors[0])
                disk_path = str(snap.get("disk_path") or anchors[0])
                disks: dict[str, dict[str, float]] = {}
                if snap.get("disk_total_gb") is not None and float(snap["disk_total_gb"]) > 0:
                    disks[disk_path] = {
                        "free_gb": round(float(snap["disk_free_gb"]), 1),
                        "total_gb": round(float(snap["disk_total_gb"]), 1),
                        "percent_used": round(float(snap["disk_percent"]), 1),
                    }
                for extra_anchor in anchors[1:]:
                    if extra_anchor.upper() == disk_path.upper():
                        continue
                    try:
                        usage = psutil.disk_usage(extra_anchor)
                        disks[extra_anchor] = {
                            "free_gb": round(usage.free / (1024**3), 1),
                            "total_gb": round(usage.total / (1024**3), 1),
                            "percent_used": round(float(usage.percent), 1),
                        }
                    except OSError:
                        continue

                batt_pct = snap.get("battery_percent")
                if batt_pct is None:
                    battery_info: dict[str, Any] = {
                        "has_battery": False,
                        "power_source": "AC",
                    }
                else:
                    battery_info = {
                        "has_battery": True,
                        "percent": round(float(batt_pct)),
                        "plugged_in": bool(snap.get("battery_plugged")),
                        "minutes_left": None,
                    }

                uptime_s = max(0.0, float(snap.get("uptime_seconds", 0.0)))
                return {
                    "cpu_percent": round(float(snap["cpu_percent"]), 1),
                    "cpu_cores_logical": int(snap.get("cpu_cores_logical") or 1),
                    "ram_used_gb": round(float(snap["ram_used_gb"]), 2),
                    "ram_total_gb": round(float(snap["ram_total_gb"]), 2),
                    "ram_percent": round(float(snap["ram_percent"]), 1),
                    "disks": disks,
                    "battery": battery_info,
                    "uptime": _format_uptime(uptime_s),
                }
            except OSError:
                pass

        cpu_percent = round(float(psutil.cpu_percent(interval=None)), 1)
        vm = psutil.virtual_memory()

        disks = {}
        for anchor in anchors:
            try:
                usage = psutil.disk_usage(anchor)
                disks[anchor] = {
                    "free_gb": round(usage.free / (1024**3), 1),
                    "total_gb": round(usage.total / (1024**3), 1),
                    "percent_used": round(float(usage.percent), 1),
                }
            except OSError:
                continue

        batt = psutil.sensors_battery()
        if batt is None:
            battery_info = {
                "has_battery": False,
                "power_source": "AC",
            }
        else:
            secs = getattr(batt, "secsleft", None)
            minutes_left: int | None = None
            if isinstance(secs, (int, float)) and secs > 0:
                minutes_left = round(secs / 60.0)
            battery_info = {
                "has_battery": True,
                "percent": round(float(batt.percent)),
                "plugged_in": bool(batt.power_plugged),
                "minutes_left": minutes_left,
            }

        uptime_s = max(0.0, time.time() - float(psutil.boot_time()))
        return {
            "cpu_percent": cpu_percent,
            "cpu_cores_logical": psutil.cpu_count(logical=True) or 1,
            "ram_used_gb": round(vm.used / (1024**3), 2),
            "ram_total_gb": round(vm.total / (1024**3), 2),
            "ram_percent": round(float(vm.percent), 1),
            "disks": disks,
            "battery": battery_info,
            "uptime": _format_uptime(uptime_s),
        }

    def _with_endpoint_volume(self, fn: Callable[[Any], Any]) -> Any:
        import comtypes
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        comtypes.CoInitialize()
        try:
            speakers = AudioUtilities.GetSpeakers()
            if speakers is None:
                raise RuntimeError("No default audio output device found.")
            endpoint = getattr(speakers, "EndpointVolume", None)
            if endpoint is None:
                raw_iface = speakers.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
                endpoint = ctypes.cast(raw_iface, ctypes.POINTER(IAudioEndpointVolume))
            return fn(endpoint)
        finally:
            comtypes.CoUninitialize()

    def get_volume(self) -> tuple[int, bool]:
        """Read current Windows master speaker volume (0..100) and mute state."""
        rs = rs_module()
        if rs is not None:
            try:
                level, muted = rs.get_volume_fast()
                return _clamp_percent(int(level)), bool(muted)
            except OSError:
                pass

        def _read(ep: Any) -> tuple[int, bool]:
            scalar = float(ep.GetMasterVolumeLevelScalar())
            muted = bool(ep.GetMute())
            return _clamp_percent(round(scalar * 100)), muted

        return self._with_endpoint_volume(_read)

    def set_volume(self, level: int) -> tuple[int, bool]:
        """Set Windows master speaker volume (0..100)."""
        clamped = _clamp_percent(level)
        rs = rs_module()
        if rs is not None:
            try:
                updated, muted = rs.set_volume_fast(clamped)
                return _clamp_percent(int(updated)), bool(muted)
            except OSError:
                pass

        def _write(ep: Any) -> tuple[int, bool]:
            ep.SetMasterVolumeLevelScalar(clamped / 100.0, None)
            muted = bool(ep.GetMute())
            return clamped, muted

        return self._with_endpoint_volume(_write)

    def set_mute(self, muted: bool) -> tuple[int, bool]:
        """Mute or unmute the default Windows speaker endpoint."""
        flag = bool(muted)
        rs = rs_module()
        if rs is not None:
            try:
                level, is_muted = rs.set_mute_fast(flag)
                return _clamp_percent(int(level)), bool(is_muted)
            except OSError:
                pass

        def _write(ep: Any) -> tuple[int, bool]:
            ep.SetMute(1 if flag else 0, None)
            scalar = float(ep.GetMasterVolumeLevelScalar())
            return _clamp_percent(round(scalar * 100)), flag

        return self._with_endpoint_volume(_write)

    def get_brightness(self) -> int:
        """Read primary monitor brightness via screen-brightness-control."""
        import screen_brightness_control as sbc

        val = sbc.get_brightness(display=0)
        if isinstance(val, list):
            if not val:
                raise RuntimeError("No controllable display detected.")
            return _clamp_percent(round(float(val[0])))
        return _clamp_percent(round(float(val)))

    def set_brightness(self, level: int) -> int:
        """Set primary monitor brightness (0..100)."""
        import screen_brightness_control as sbc

        clamped = _clamp_percent(level)
        sbc.set_brightness(clamped, display=0)
        return clamped

    def power_action(
        self,
        action: Literal["lock", "sleep", "restart", "shutdown"],
        delay_seconds: int = 0,
    ) -> str:
        """Trigger Windows lock, sleep, restart, or shutdown."""
        if action == "lock":
            rs = rs_module()
            if rs is not None:
                try:
                    if bool(rs.lock_workstation_fast()):
                        return "Workstation locked."
                    raise RuntimeError("Windows LockWorkStation failed.")
                except OSError:
                    pass
            ok = bool(ctypes.windll.user32.LockWorkStation())
            if not ok:
                raise RuntimeError("Windows LockWorkStation failed.")
            return "Workstation locked."
        if action == "sleep":
            rs = rs_module()
            if rs is not None:
                try:
                    if bool(rs.suspend_system_fast()):
                        return "System entering sleep mode."
                    raise RuntimeError("Windows SetSuspendState failed.")
                except OSError:
                    pass
            ok = bool(ctypes.windll.powrprof.SetSuspendState(0, 1, 0))
            if not ok:
                raise RuntimeError("Windows SetSuspendState failed.")
            return "System entering sleep mode."
        delay = max(0, min(300, int(delay_seconds)))
        flag = "/r" if action == "restart" else "/s"
        shutdown_exe = (
            shutil.which("shutdown")
            or str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "shutdown.exe")
        )
        subprocess.run(  # noqa: S603 - fixed shutdown executable path and validated flags
            [shutdown_exe, flag, "/t", str(delay)],
            check=True,
            shell=False,
            capture_output=True,
            text=True,
        )
        verb = "Restart" if action == "restart" else "Shutdown"
        return f"{verb} scheduled in {delay}s."


async def _apply_percent_action(
    *,
    action: Literal["get", "set", "change"],
    level: int | None,
    delta: int | None,
    getter: Callable[[], int],
    setter: Callable[[int], int],
    metric_name: str,
) -> tuple[bool, int | None, str | None]:
    if action == "get":
        current = await asyncio.to_thread(getter)
        return True, current, None
    if action == "set":
        if level is None:
            return False, None, f"'level' (0-100) is required when action='set' for {metric_name}."
        updated = await asyncio.to_thread(setter, _clamp_percent(level))
        return True, updated, None
    if delta is None:
        return (
            False,
            None,
            f"'delta' (-100..100) is required when action='change' for {metric_name}.",
        )
    current = await asyncio.to_thread(getter)
    updated = await asyncio.to_thread(setter, _clamp_percent(current + delta))
    return True, updated, None


class GetSystemStatusTool(BaseTool):
    """Returns Windows CPU, RAM, disk, battery, and uptime stats."""

    name = "get_system_status"
    description = (
        "Get current Windows PC telemetry: CPU usage, RAM usage, disk space, "
        "battery percentage/charging state, and system uptime."
    )
    risk_tier = RiskTier.SAFE
    args_schema = EmptyArgs

    def __init__(self, backend: SystemBackend | None = None) -> None:
        self._backend = backend or WindowsSystemBackend()

    async def execute(self, _args: EmptyArgs) -> ToolResult:
        status = await asyncio.to_thread(self._backend.get_system_status)
        return ToolResult(success=True, data=status)


class AudioVolumeArgs(BaseModel):
    """Arguments accepted by audio_volume."""

    action: Literal["get", "set", "change", "mute", "unmute"] = Field(
        description="Operation: 'get', 'set', 'change', 'mute', or 'unmute'."
    )
    level: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Target volume percentage (0-100) when action='set'.",
    )
    delta: int | None = Field(
        default=None,
        ge=-100,
        le=100,
        description="Relative volume adjustment (-100 to 100) when action='change'.",
    )


class AudioVolumeTool(BaseTool):
    """Gets, sets, adjusts, mutes, or unmutes Windows master speaker volume."""

    name = "audio_volume"
    description = (
        "Control Windows master speaker volume: read volume ('get'), set exact percent "
        "('set'), adjust up/down ('change'), or mute/unmute ('mute'/'unmute')."
    )
    risk_tier = RiskTier.SAFE
    args_schema = AudioVolumeArgs

    def __init__(self, backend: SystemBackend | None = None) -> None:
        self._backend = backend or WindowsSystemBackend()

    async def execute(self, args: AudioVolumeArgs) -> ToolResult:
        if args.action in {"mute", "unmute"}:
            level, muted = await asyncio.to_thread(self._backend.set_mute, args.action == "mute")
            return ToolResult(success=True, data={"volume_percent": level, "muted": muted})

        if args.action == "get":
            level, muted = await asyncio.to_thread(self._backend.get_volume)
            return ToolResult(success=True, data={"volume_percent": level, "muted": muted})

        def _get_vol() -> int:
            return self._backend.get_volume()[0]

        def _set_vol(target: int) -> int:
            return self._backend.set_volume(target)[0]

        ok, updated, err = await _apply_percent_action(
            action=args.action,
            level=args.level,
            delta=args.delta,
            getter=_get_vol,
            setter=_set_vol,
            metric_name="audio_volume",
        )
        if not ok or updated is None:
            return ToolResult(success=False, error=err)
        _, muted = await asyncio.to_thread(self._backend.get_volume)
        return ToolResult(success=True, data={"volume_percent": updated, "muted": muted})


class ScreenBrightnessArgs(BaseModel):
    """Arguments accepted by screen_brightness."""

    action: Literal["get", "set", "change"] = Field(
        description="Operation: 'get', 'set', or 'change'."
    )
    level: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Target brightness percentage (0-100) when action='set'.",
    )
    delta: int | None = Field(
        default=None,
        ge=-100,
        le=100,
        description="Relative brightness adjustment (-100 to 100) when action='change'.",
    )


class ScreenBrightnessTool(BaseTool):
    """Gets, sets, or adjusts Windows screen brightness."""

    name = "screen_brightness"
    description = (
        "Read or adjust the Windows display brightness (0-100%) using 'get', 'set', or 'change'."
    )
    risk_tier = RiskTier.SAFE
    args_schema = ScreenBrightnessArgs

    def __init__(self, backend: SystemBackend | None = None) -> None:
        self._backend = backend or WindowsSystemBackend()

    async def execute(self, args: ScreenBrightnessArgs) -> ToolResult:
        try:
            ok, value, err = await _apply_percent_action(
                action=args.action,
                level=args.level,
                delta=args.delta,
                getter=self._backend.get_brightness,
                setter=self._backend.set_brightness,
                metric_name="screen_brightness",
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                error=f"Display brightness control unavailable: {exc}",
            )
        if not ok or value is None:
            return ToolResult(success=False, error=err)
        return ToolResult(success=True, data={"brightness_percent": value})


class PowerControlArgs(BaseModel):
    """Arguments accepted by power_control."""

    action: Literal["lock", "sleep", "restart", "shutdown"] = Field(
        description="Windows power action: 'lock', 'sleep', 'restart', or 'shutdown'."
    )
    delay_seconds: int = Field(
        default=0,
        ge=0,
        le=300,
        description="Optional delay in seconds before restart or shutdown.",
    )


class PowerControlTool(BaseTool):
    """Performs Tier-2 confirmed Windows power actions (lock, sleep, restart, shutdown)."""

    name = "power_control"
    description = (
        "Lock screen, put PC to sleep, restart, or shut down Windows. "
        "Always requires explicit user confirmation."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = PowerControlArgs

    def __init__(self, backend: SystemBackend | None = None) -> None:
        self._backend = backend or WindowsSystemBackend()

    async def execute(self, args: PowerControlArgs) -> ToolResult:
        message = await asyncio.to_thread(
            self._backend.power_action,
            args.action,
            args.delay_seconds,
        )
        return ToolResult(
            success=True,
            data={
                "action": args.action,
                "delay_seconds": args.delay_seconds,
                "message": message,
            },
        )
