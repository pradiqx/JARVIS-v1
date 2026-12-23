"""Unit tests for Inch 10 screen capture utilities, privacy filters, controller, and tools."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from jarvis.config.settings import load_settings
from jarvis.core import EventBus, ScreenVisionStatusEvent
from jarvis.security import SecurityPolicyEngine
from jarvis.security.tiers import RiskTier
from jarvis.tools.builtin.screen_vision import (
    LookAtScreenArgs,
    LookAtScreenTool,
    RawCapture,
    ScreenVisionController,
    SetScreenVisionArgs,
    SetScreenVisionTool,
    WindowBounds,
    encode_resized_jpeg,
    frame_diff_ratio,
    is_sensitive_window,
    parse_vision_target,
)


def _solid_rgb(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    arr = np.zeros((height, width, 3), dtype=np.uint8)
    arr[:, :, 0] = rgb[0]
    arr[:, :, 1] = rgb[1]
    arr[:, :, 2] = rgb[2]
    return arr.tobytes()


class _FakeCaptureBackend:
    def __init__(self) -> None:
        self.locked = False
        self.color = (40, 90, 180)
        self.window_title = "main.py - Visual Studio Code"
        self.process_name = "Code.exe"
        self.calls = 0

    def is_workstation_locked(self) -> bool:
        return self.locked

    def get_foreground_window(self) -> WindowBounds | None:
        return WindowBounds(
            hwnd=101,
            title=self.window_title,
            process_name=self.process_name,
            left=0,
            top=0,
            width=1920,
            height=1080,
        )

    def find_window(self, query: str) -> WindowBounds | None:
        if query.lower() in self.window_title.lower() or query.lower() in self.process_name.lower():
            return self.get_foreground_window()
        return None

    def capture_target(self, target: str) -> RawCapture:
        self.calls += 1
        return RawCapture(
            rgb_bytes=_solid_rgb(1920, 1080, self.color),
            width=1920,
            height=1080,
            target_label=target,
            window_title=self.window_title,
            process_name=self.process_name,
        )


def test_encode_resized_jpeg_and_frame_diff() -> None:
    rgb_a = _solid_rgb(2560, 1440, (20, 30, 40))
    jpeg_a, w, h, thumb_a = encode_resized_jpeg(
        rgb_a, 2560, 1440, max_width=1280, max_height=720, quality=75
    )

    assert (w, h) == (1280, 720)
    assert jpeg_a.startswith(b"\xff\xd8\xff")
    with Image.open(io.BytesIO(jpeg_a)) as decoded:
        assert decoded.size == (1280, 720)

    rgb_b = _solid_rgb(2560, 1440, (20, 30, 40))
    _, _, _, thumb_b = encode_resized_jpeg(
        rgb_b, 2560, 1440, max_width=1280, max_height=720, quality=75
    )
    assert frame_diff_ratio(thumb_a, thumb_b) < 0.001

    rgb_c = _solid_rgb(2560, 1440, (230, 230, 230))
    _, _, _, thumb_c = encode_resized_jpeg(
        rgb_c, 2560, 1440, max_width=1280, max_height=720, quality=75
    )
    assert frame_diff_ratio(thumb_a, thumb_c) > 0.5


def test_sensitive_window_and_target_parser() -> None:
    patterns = [".env", "bitwarden", "1password", "credential manager"]
    assert is_sensitive_window(".env - Visual Studio Code", "Code.exe", patterns) == ".env"
    assert is_sensitive_window("Vault", "Bitwarden.exe", patterns) == "bitwarden"
    assert is_sensitive_window("Windows Lock Screen", "LockApp.exe", patterns) == "lockapp.exe"
    assert is_sensitive_window("PowerShell", "WindowsTerminal.exe", patterns) is None

    assert parse_vision_target("primary") == ("primary", "primary")
    assert parse_vision_target("active_window") == ("active_window", "active_window")
    assert parse_vision_target("monitor:2") == ("monitor", "2")
    assert parse_vision_target("window:VS Code") == ("window", "VS Code")
    with pytest.raises(ValueError):
        parse_vision_target("monitor:0")


async def test_controller_diff_gating_privacy_filters_and_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    policy = SecurityPolicyEngine(settings.security)
    bus = EventBus()
    backend = _FakeCaptureBackend()
    sent_frames: list[bytes] = []
    status_events: list[ScreenVisionStatusEvent] = []
    bus.subscribe(ScreenVisionStatusEvent, status_events.append)

    async def _send(data: bytes) -> None:
        sent_frames.append(data)

    controller = ScreenVisionController(
        vision_config=settings.vision,
        policy_engine=policy,
        event_bus=bus,
        backend=backend,
        frame_sender=_send,
    )

    set_tool = SetScreenVisionTool(controller)
    look_tool = LookAtScreenTool(controller)

    assert set_tool.effective_risk_tier(SetScreenVisionArgs(enabled=True)) == RiskTier.RESTRICTED
    assert set_tool.effective_risk_tier(SetScreenVisionArgs(enabled=False)) == RiskTier.SAFE
    assert look_tool.requires_opt_in_key == "screen_vision"

    # Enable via SetScreenVisionTool -> turns opt-in ON and sends initial frame
    res_on = await set_tool.execute(SetScreenVisionArgs(enabled=True, target="primary"))
    assert res_on.success is True
    assert res_on.data["initial_frame_sent"] is True
    assert policy.is_opted_in("screen_vision") is True
    assert len(sent_frames) == 1

    # Unchanged pixels -> diff gate skips frame
    static_out = await controller.capture_and_send(force=False)
    assert static_out.status == "skipped_static"
    assert controller.stats["frames_skipped_static"] == 1
    assert len(sent_frames) == 1

    # Changed pixels -> transmits second frame
    backend.color = (220, 210, 190)
    changed_out = await controller.capture_and_send(force=False)
    assert changed_out.status == "captured"
    assert len(sent_frames) == 2

    # Sensitive window title skips capture cleanly
    backend.window_title = "secrets.env - Notepad"
    sens_out = await controller.capture_and_send(force=True)
    assert sens_out.status == "skipped_sensitive"
    assert controller.stats["frames_skipped_sensitive"] == 1

    # Locked workstation skips capture cleanly
    backend.window_title = "main.py - Visual Studio Code"
    backend.locked = True
    locked_out = await controller.capture_and_send(force=True)
    assert locked_out.status == "locked"
    backend.locked = False

    # LookAtScreenTool forced snapshot succeeds while opted in
    snap_res = await look_tool.execute(LookAtScreenArgs(target="active_window"))
    assert snap_res.success is True
    assert snap_res.data["width"] == 1280
    assert len(sent_frames) == 3

    # Idle heartbeat allows periodic resend even on static pixels
    controller._vision_cfg.idle_heartbeat_seconds = 0.01  # noqa: SLF001
    await asyncio.sleep(0.02)
    hb_out = await controller.capture_and_send(force=False)
    assert hb_out.status == "captured"
    assert len(sent_frames) == 4

    # Turning off disables opt-in immediately
    res_off = await set_tool.execute(SetScreenVisionArgs(enabled=False))
    assert res_off.success is True
    assert policy.is_opted_in("screen_vision") is False
    assert [e.enabled for e in status_events] == [True, False]
