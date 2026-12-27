"""Tier-3 opt-in Windows screen capture, pixel-diff throttling, and vision tools."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import io
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import mss
import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import VisionConfig
from jarvis.core.event_bus import EventBus
from jarvis.core.events import ScreenVisionStatusEvent
from jarvis.security.policy_engine import SecurityPolicyEngine
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult
from jarvis.tools.builtin.apps_launcher import RunningWindow, WindowsAppLauncherBackend

logger = get_logger("jarvis.tools.screen_vision")

FrameSender = Callable[[bytes], Awaitable[None]]

_DESKTOP_SWITCHDESKTOP = 0x0100
_LOCK_PROCESS_NAMES = frozenset({"lockapp.exe", "logonui.exe"})
_THUMB_SIZE = (32, 18)


@dataclass(frozen=True)
class WindowBounds:
    """Visible window descriptor with screen bounding box in virtual desktop pixels."""

    hwnd: int
    title: str
    process_name: str
    left: int
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class RawCapture:
    """Uncompressed RGB screen or window capture returned by a backend."""

    rgb_bytes: bytes
    width: int
    height: int
    target_label: str
    window_title: str = ""
    process_name: str = ""


@dataclass(frozen=True)
class CaptureOutcome:
    """Result of capturing, privacy-checking, encoding, and diff-gating a frame."""

    status: Literal["captured", "skipped_static", "skipped_sensitive", "locked", "error"]
    jpeg_bytes: bytes | None = None
    width: int = 0
    height: int = 0
    diff_ratio: float = 0.0
    target: str = "primary"
    reason: str = ""


class ScreenCaptureBackend(Protocol):
    """Injectable Windows desktop/window screenshot backend."""

    def is_workstation_locked(self) -> bool:
        """Return True when the Windows session is locked or showing a secure desktop."""

    def get_foreground_window(self) -> WindowBounds | None:
        """Return active foreground window details, or None if unavailable."""

    def find_window(self, query: str) -> WindowBounds | None:
        """Find a visible non-minimized window matching title or process name."""

    def capture_target(self, target: str) -> RawCapture:
        """Capture RGB pixels for 'primary', 'active_window', 'window:<q>', or 'monitor:<n>'."""


def is_sensitive_window(
    title: str,
    process_name: str,
    blocked_patterns: Sequence[str],
) -> str | None:
    """Return matching blocked pattern if window title/process looks sensitive."""
    combined = f"{title} {process_name}".strip().lower()
    if not combined:
        return None
    if process_name.strip().lower() in _LOCK_PROCESS_NAMES:
        return process_name.strip().lower()
    for raw_pat in blocked_patterns:
        pat = raw_pat.strip().lower()
        if pat and pat in combined:
            return raw_pat.strip()
    return None


def encode_resized_jpeg(
    rgb_bytes: bytes,
    width: int,
    height: int,
    *,
    max_width: int,
    max_height: int,
    quality: int,
) -> tuple[bytes, int, int, np.ndarray]:
    """Proportionally resize raw RGB pixels to fit bounds and return JPEG + luma thumbnail."""
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid capture dimensions: {width}x{height}")
    image = Image.frombytes("RGB", (width, height), rgb_bytes)
    scale = min(1.0, max_width / float(width), max_height / float(height))
    if scale < 1.0:
        out_w = max(1, int(round(width * scale)))
        out_h = max(1, int(round(height * scale)))
        image = image.resize((out_w, out_h), Image.Resampling.LANCZOS)
    else:
        out_w, out_h = width, height

    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality)
    thumb_img = image.convert("L").resize(_THUMB_SIZE, Image.Resampling.BILINEAR)
    thumb = np.asarray(thumb_img, dtype=np.float32) / 255.0
    return buf.getvalue(), out_w, out_h, thumb


def frame_diff_ratio(prev_thumb: np.ndarray | None, curr_thumb: np.ndarray) -> float:
    """Return normalized Mean Absolute Difference in [0.0, 1.0] between luma thumbnails."""
    if prev_thumb is None or prev_thumb.shape != curr_thumb.shape:
        return 1.0
    return float(np.mean(np.abs(prev_thumb - curr_thumb)))


def parse_vision_target(target: str | None, default_target: str = "primary") -> tuple[str, str]:
    """Normalize user/tool target string into (mode, value)."""
    cleaned = (target or default_target or "primary").strip()
    lower = cleaned.lower()
    if not lower or lower in {"primary", "screen", "full", "desktop", "main"}:
        return ("primary", "primary")
    if lower in {"active", "active_window", "foreground", "current_window"}:
        return ("active_window", "active_window")
    if lower.startswith("monitor:"):
        idx_str = cleaned.split(":", 1)[1].strip()
        if not idx_str.isdigit() or int(idx_str) < 1:
            raise ValueError(f"Invalid monitor target '{cleaned}'. Use e.g. 'monitor:1'.")
        return ("monitor", idx_str)
    if lower.startswith("window:"):
        query = cleaned.split(":", 1)[1].strip()
        if not query:
            raise ValueError("Window target cannot be empty. Use e.g. 'window:vscode'.")
        return ("window", query)
    return ("window", cleaned)


class WindowsScreenCaptureBackend:
    """Native Windows desktop/window capture using Win32 ctypes and thread-local mss."""

    def __init__(self, launcher_backend: WindowsAppLauncherBackend | None = None) -> None:
        self._launcher = launcher_backend or WindowsAppLauncherBackend()

    def is_workstation_locked(self) -> bool:
        """Return True when input desktop switch is blocked (lock screen or UAC)."""
        user32 = getattr(ctypes, "windll", None)
        if user32 is None:
            return False
        u32 = user32.user32
        with contextlib.suppress(Exception):
            hdesk = u32.OpenInputDesktop(0, False, _DESKTOP_SWITCHDESKTOP)
            if not hdesk:
                return True
            u32.CloseDesktop(hdesk)
        fg = self.get_foreground_window()
        return fg is not None and fg.process_name.lower() in _LOCK_PROCESS_NAMES

    def _window_bounds_for_hwnd(
        self, hwnd: int, title: str, process_name: str
    ) -> WindowBounds | None:
        windll = getattr(ctypes, "windll", None)
        if windll is None or not hwnd:
            return None
        u32 = windll.user32
        if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
            return None
        rect = (ctypes.c_long * 4)()
        if not u32.GetWindowRect(hwnd, rect):
            return None
        left, top, right, bottom = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
        width = right - left
        height = bottom - top
        if width <= 0 or height <= 0:
            return None
        return WindowBounds(
            hwnd=int(hwnd),
            title=title,
            process_name=process_name,
            left=left,
            top=top,
            width=width,
            height=height,
        )

    def get_foreground_window(self) -> WindowBounds | None:
        """Return active foreground window title, process name, and bounding rect."""
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return None
        u32 = windll.user32
        hwnd = int(u32.GetForegroundWindow() or 0)
        if not hwnd:
            return None
        length = int(u32.GetWindowTextLengthW(hwnd))
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            u32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
        pid = ctypes.c_ulong(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = "unknown"
        if pid.value > 0:
            with contextlib.suppress(Exception):
                import psutil

                proc_name = psutil.Process(int(pid.value)).name()
        return self._window_bounds_for_hwnd(hwnd, title, proc_name)

    def find_window(self, query: str) -> WindowBounds | None:
        """Locate the best matching non-minimized window by title or process name."""
        needle = query.strip().lower()
        if not needle:
            return None
        windows: list[RunningWindow] = self._launcher.list_running_windows()
        scored: list[tuple[int, WindowBounds]] = []
        for win in windows:
            title_l = win.title.lower()
            proc_l = win.process_name.lower()
            if needle in (title_l, proc_l, proc_l.removesuffix(".exe")):
                score = 3
            elif needle in title_l:
                score = 2
            elif needle in proc_l:
                score = 1
            else:
                continue
            bounds = self._window_bounds_for_hwnd(win.hwnd, win.title, win.process_name)
            if bounds is not None:
                scored.append((score, bounds))
        if not scored:
            return None
        scored.sort(key=lambda item: (item[0], item[1].width * item[1].height), reverse=True)
        return scored[0][1]

    @staticmethod
    def _clamp_to_virtual_desktop(
        bounds: WindowBounds, virtual_mon: dict[str, int]
    ) -> dict[str, int]:
        vx1 = int(virtual_mon["left"])
        vy1 = int(virtual_mon["top"])
        vx2 = vx1 + int(virtual_mon["width"])
        vy2 = vy1 + int(virtual_mon["height"])

        left = max(vx1, bounds.left)
        top = max(vy1, bounds.top)
        right = min(vx2, bounds.left + bounds.width)
        bottom = min(vy2, bounds.top + bounds.height)
        if right <= left or bottom <= top:
            raise RuntimeError(
                f"Window '{bounds.title}' lies completely outside visible desktop bounds."
            )
        return {
            "left": left,
            "top": top,
            "width": right - left,
            "height": bottom - top,
        }

    def capture_target(self, target: str) -> RawCapture:
        """Capture target monitor or window RGB buffer via a thread-local mss instance."""
        mode, value = parse_vision_target(target)
        fg = self.get_foreground_window()

        with mss.mss() as sct:
            monitors = sct.monitors
            if not monitors:
                raise RuntimeError("No display monitors reported by mss.")
            virtual = monitors[0]

            if mode == "primary":
                region = monitors[1] if len(monitors) > 1 else virtual
                win_title = fg.title if fg else ""
                proc_name = fg.process_name if fg else ""
                target_label = "primary"
            elif mode == "monitor":
                idx = int(value)
                if idx >= len(monitors):
                    available = max(1, len(monitors) - 1)
                    raise ValueError(
                        f"Monitor {idx} not found (available monitors: 1..{available})."
                    )
                region = monitors[idx]
                win_title = fg.title if fg else ""
                proc_name = fg.process_name if fg else ""
                target_label = f"monitor:{idx}"
            elif mode == "active_window":
                if fg is None:
                    region = monitors[1] if len(monitors) > 1 else virtual
                    win_title = ""
                    proc_name = ""
                    target_label = "primary"
                else:
                    region = self._clamp_to_virtual_desktop(fg, virtual)
                    win_title = fg.title
                    proc_name = fg.process_name
                    target_label = "active_window"
            else:
                win = self.find_window(value)
                if win is None:
                    raise RuntimeError(f"No visible non-minimized window matching '{value}'.")
                region = self._clamp_to_virtual_desktop(win, virtual)
                win_title = win.title
                proc_name = win.process_name
                target_label = f"window:{win.title}"

            shot = sct.grab(region)
            return RawCapture(
                rgb_bytes=shot.rgb,
                width=int(shot.width),
                height=int(shot.height),
                target_label=target_label,
                window_title=win_title,
                process_name=proc_name,
            )


class ScreenVisionController:
    """Stateful coordinator for Tier-3 opt-in gating, frame diffing, and EventBus updates."""

    def __init__(
        self,
        vision_config: VisionConfig,
        policy_engine: SecurityPolicyEngine,
        event_bus: EventBus,
        backend: ScreenCaptureBackend | None = None,
        frame_sender: FrameSender | None = None,
    ) -> None:
        self._vision_cfg = vision_config
        self._policy = policy_engine
        self._bus = event_bus
        self._backend = backend or WindowsScreenCaptureBackend()
        self._frame_sender = frame_sender

        self._streaming_active = False
        self._target: str = vision_config.default_target
        self._last_thumb: np.ndarray | None = None
        self._last_sent_ts: float = 0.0

        self._frames_sent = 0
        self._frames_skipped_static = 0
        self._frames_skipped_sensitive = 0
        self._last_error: str | None = None
        self._last_preview_jpeg: bytes | None = None
        self._last_preview_meta: dict[str, Any] = {}
        self._capture_lock = asyncio.Lock()

    def set_frame_sender(self, sender: FrameSender | None) -> None:
        """Register or replace async JPEG frame sender callback."""
        self._frame_sender = sender

    @property
    def enabled(self) -> bool:
        """Return True when Tier-3 'screen_vision' opt-in is active."""
        return self._policy.is_opted_in("screen_vision")

    @property
    def streaming_active(self) -> bool:
        """Return True when background throttled streaming is enabled."""
        return self.enabled and self._streaming_active

    @property
    def target(self) -> str:
        """Active capture target string."""
        return self._target

    @property
    def last_preview(self) -> tuple[bytes | None, dict[str, Any]]:
        """Return cached `(jpeg_bytes, meta)` from the most recent captured frame."""
        return self._last_preview_jpeg, dict(self._last_preview_meta)

    @property
    def stats(self) -> dict[str, Any]:
        """Snapshot of screen vision status and frame counters."""
        return {
            "enabled": self.enabled,
            "streaming": self.streaming_active,
            "target": self._target,
            "frames_sent": self._frames_sent,
            "frames_skipped_static": self._frames_skipped_static,
            "frames_skipped_sensitive": self._frames_skipped_sensitive,
            "last_error": self._last_error,
        }

    async def enable(
        self,
        *,
        target: str | None = None,
        streaming: bool = True,
        reason: str = "opt_in",
    ) -> dict[str, Any]:
        """Enable Tier-3 screen vision opt-in and optionally start live diff-gated streaming."""
        if target is not None:
            parse_vision_target(target, self._vision_cfg.default_target)
            self._target = target.strip() or self._vision_cfg.default_target
        elif not self._target:
            self._target = self._vision_cfg.default_target

        self._policy.set_opt_in("screen_vision", True)
        self._streaming_active = streaming
        self._last_thumb = None
        self._last_sent_ts = 0.0
        self._last_error = None

        await self._bus.publish(
            ScreenVisionStatusEvent(
                enabled=True,
                streaming=streaming,
                target=self._target,
                reason=reason,
                source="tools.screen_vision",
            )
        )
        return self.stats

    async def disable(self, *, reason: str = "manual") -> dict[str, Any]:
        """Disable screen vision immediately and clear cached pixel baseline."""
        was_enabled = self.enabled or self._streaming_active
        self._policy.set_opt_in("screen_vision", False)
        self._streaming_active = False
        self._last_thumb = None
        self._last_sent_ts = 0.0
        self._last_preview_jpeg = None
        self._last_preview_meta = {}
        if was_enabled:
            await self._bus.publish(
                ScreenVisionStatusEvent(
                    enabled=False,
                    streaming=False,
                    target=self._target,
                    reason=reason,
                    source="tools.screen_vision",
                )
            )
        return self.stats

    async def set_target(self, target: str) -> str:
        """Update active capture target and reset diff baseline."""
        parse_vision_target(target, self._vision_cfg.default_target)
        self._target = target.strip() or self._vision_cfg.default_target
        self._last_thumb = None
        self._last_sent_ts = 0.0
        await self._bus.publish(
            ScreenVisionStatusEvent(
                enabled=self.enabled,
                streaming=self.streaming_active,
                target=self._target,
                reason="retarget",
                source="tools.screen_vision",
            )
        )
        return self._target

    async def capture_and_prepare(
        self,
        target_override: str | None = None,
        *,
        force: bool = False,
    ) -> CaptureOutcome:
        """Capture frame off-thread, apply lock/sensitive filters, resize JPEG, and diff-gate."""
        effective_target = (target_override or self._target or "primary").strip()
        async with self._capture_lock:
            locked = await asyncio.to_thread(self._backend.is_workstation_locked)
            if locked:
                self._frames_skipped_sensitive += 1
                self._last_error = "Workstation is locked or on a secure desktop."
                return CaptureOutcome(
                    status="locked",
                    target=effective_target,
                    reason=self._last_error,
                )

            try:
                raw = await asyncio.to_thread(self._backend.capture_target, effective_target)
            except Exception as exc:
                self._last_error = str(exc)
                return CaptureOutcome(
                    status="error",
                    target=effective_target,
                    reason=self._last_error,
                )

            matched_sensitive = is_sensitive_window(
                raw.window_title,
                raw.process_name,
                self._vision_cfg.blocked_window_patterns,
            )
            if matched_sensitive is not None:
                self._frames_skipped_sensitive += 1
                self._last_error = f"Skipped sensitive window matching '{matched_sensitive}'."
                return CaptureOutcome(
                    status="skipped_sensitive",
                    target=raw.target_label,
                    reason=self._last_error,
                )

            jpeg_bytes, out_w, out_h, curr_thumb = await asyncio.to_thread(
                encode_resized_jpeg,
                raw.rgb_bytes,
                raw.width,
                raw.height,
                max_width=self._vision_cfg.max_width,
                max_height=self._vision_cfg.max_height,
                quality=self._vision_cfg.jpeg_quality,
            )

            diff = frame_diff_ratio(self._last_thumb, curr_thumb)
            now = time.monotonic()
            heartbeat = float(self._vision_cfg.idle_heartbeat_seconds)
            heartbeat_due = heartbeat > 0.0 and (now - self._last_sent_ts) >= heartbeat
            should_send = force or diff >= self._vision_cfg.diff_threshold or heartbeat_due

            if not should_send:
                self._frames_skipped_static += 1
                return CaptureOutcome(
                    status="skipped_static",
                    width=out_w,
                    height=out_h,
                    diff_ratio=diff,
                    target=raw.target_label,
                    reason="Frame change below diff_threshold.",
                )

            self._last_thumb = curr_thumb
            self._last_sent_ts = now
            self._last_error = None
            self._last_preview_jpeg = jpeg_bytes
            self._last_preview_meta = {
                "target": raw.target_label,
                "width": out_w,
                "height": out_h,
            }
            return CaptureOutcome(
                status="captured",
                jpeg_bytes=jpeg_bytes,
                width=out_w,
                height=out_h,
                diff_ratio=diff,
                target=raw.target_label,
            )

    async def capture_preview_now(self, target_override: str | None = None) -> CaptureOutcome:
        """Capture and cache a fresh screen preview frame on demand."""
        return await self.capture_and_prepare(target_override=target_override, force=True)

    async def capture_and_send(
        self,
        target_override: str | None = None,
        *,
        force: bool = False,
    ) -> CaptureOutcome:
        """Capture a frame and transmit it via frame_sender if captured."""
        outcome = await self.capture_and_prepare(target_override=target_override, force=force)
        if outcome.status == "captured" and outcome.jpeg_bytes:
            if self._frame_sender is None:
                return CaptureOutcome(
                    status="error",
                    target=outcome.target,
                    reason="No active live frame sender configured.",
                )
            await self._frame_sender(outcome.jpeg_bytes)
            self._frames_sent += 1
        return outcome


class SetScreenVisionArgs(BaseModel):
    """Arguments accepted by set_screen_vision."""

    enabled: bool = Field(
        description="True to opt into Tier-3 screen sharing, False to stop sharing immediately."
    )
    target: str = Field(
        default="primary",
        description=(
            "Screen capture scope: 'primary', 'active_window', 'window:<title_or_app>', "
            "or 'monitor:<index>'."
        ),
    )
    streaming: bool = Field(
        default=True,
        description="True to stream changed frames at <=1 FPS; False for snapshot-only mode.",
    )


class SetScreenVisionTool(BaseTool):
    """Enables (with Tier-3 confirmation) or disables JARVIS screen vision sharing."""

    name = "set_screen_vision"
    description = (
        "Turn JARVIS screen vision ON or OFF. Enabling screen sharing requires explicit user "
        "approval (Tier 3 privacy opt-in) and captures an initial snapshot immediately; "
        "disabling stops sharing immediately."
    )
    risk_tier = RiskTier.RESTRICTED
    args_schema = SetScreenVisionArgs

    def __init__(self, controller: ScreenVisionController) -> None:
        self._controller = controller

    def effective_risk_tier(self, args: SetScreenVisionArgs) -> RiskTier:
        """Turning vision off is instant/safe; turning it on enforces Tier-3 confirmation."""
        return RiskTier.RESTRICTED if args.enabled else RiskTier.SAFE

    def summarize_call(self, args: SetScreenVisionArgs) -> str:
        if not args.enabled:
            return "Disable screen vision sharing"
        mode = "live stream" if args.streaming else "snapshot mode"
        return f"Enable Tier-3 screen vision ({mode}, target='{args.target}')"

    async def execute(self, args: SetScreenVisionArgs) -> ToolResult:
        if not args.enabled:
            stats = await self._controller.disable(reason="voice_tool")
            return ToolResult(success=True, data={"message": "Screen vision turned OFF.", **stats})

        try:
            parse_vision_target(args.target)
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))

        stats = await self._controller.enable(
            target=args.target,
            streaming=args.streaming,
            reason="voice_tool",
        )
        initial = await self._controller.capture_and_send(target_override=args.target, force=True)
        return ToolResult(
            success=True,
            data={
                "message": "Screen vision turned ON.",
                "initial_frame_status": initial.status,
                "initial_frame_sent": initial.status == "captured",
                "frame_width": initial.width,
                "frame_height": initial.height,
                **stats,
            },
        )


class LookAtScreenArgs(BaseModel):
    """Arguments accepted by look_at_screen."""

    target: str | None = Field(
        default=None,
        description=(
            "Optional capture override: 'primary', 'active_window', 'window:<title_or_app>', "
            "or 'monitor:<index>'."
        ),
    )
    focus_hint: str | None = Field(
        default=None,
        description="Optional short description of what area or window you are inspecting.",
    )


class LookAtScreenTool(BaseTool):
    """Captures a fresh screen/window snapshot once Tier-3 screen_vision opt-in is enabled."""

    name = "look_at_screen"
    description = (
        "Capture a fresh JPEG snapshot of the primary screen or a specific window and stream it "
        "into the live session. Requires Tier-3 screen_vision opt-in to already be enabled "
        "(call set_screen_vision(enabled=True) first if vision is currently disabled)."
    )
    risk_tier = RiskTier.SAFE
    requires_opt_in_key = "screen_vision"
    args_schema = LookAtScreenArgs

    def __init__(self, controller: ScreenVisionController) -> None:
        self._controller = controller

    async def execute(self, args: LookAtScreenArgs) -> ToolResult:
        outcome = await self._controller.capture_and_send(
            target_override=args.target,
            force=True,
        )
        if outcome.status != "captured":
            return ToolResult(
                success=False,
                error=outcome.reason or f"Unable to capture screen ({outcome.status}).",
            )
        return ToolResult(
            success=True,
            data={
                "target": outcome.target,
                "width": outcome.width,
                "height": outcome.height,
                "bytes_sent": len(outcome.jpeg_bytes or b""),
                "focus_hint": args.focus_hint,
            },
        )
