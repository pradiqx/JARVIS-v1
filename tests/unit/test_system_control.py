"""Unit tests for Windows system control tools using an injectable SystemBackend."""

from __future__ import annotations

from typing import Any, Literal

from jarvis.security import RiskTier
from jarvis.tools.base import EmptyArgs
from jarvis.tools.builtin.system_control import (
    AudioVolumeArgs,
    AudioVolumeTool,
    GetSystemStatusTool,
    PowerControlArgs,
    PowerControlTool,
    ScreenBrightnessArgs,
    ScreenBrightnessTool,
)


class _FakeSystemBackend:
    def __init__(self, has_battery: bool = True) -> None:
        self.volume = 50
        self.muted = False
        self.brightness = 70
        self.has_battery = has_battery
        self.power_calls: list[tuple[str, int]] = []
        self.brightness_error: Exception | None = None

    def get_system_status(self) -> dict[str, Any]:
        battery = (
            {"has_battery": True, "percent": 65, "plugged_in": True, "minutes_left": None}
            if self.has_battery
            else {"has_battery": False, "power_source": "AC"}
        )
        return {
            "cpu_percent": 18.5,
            "cpu_cores_logical": 12,
            "ram_used_gb": 7.2,
            "ram_total_gb": 15.7,
            "ram_percent": 45.9,
            "disks": {"D:\\": {"free_gb": 38.0, "total_gb": 238.0, "percent_used": 84.0}},
            "battery": battery,
            "uptime": "3h 15m",
        }

    def get_volume(self) -> tuple[int, bool]:
        return self.volume, self.muted

    def set_volume(self, level: int) -> tuple[int, bool]:
        self.volume = level
        return self.volume, self.muted

    def set_mute(self, muted: bool) -> tuple[int, bool]:
        self.muted = muted
        return self.volume, self.muted

    def get_brightness(self) -> int:
        if self.brightness_error is not None:
            raise self.brightness_error
        return self.brightness

    def set_brightness(self, level: int) -> int:
        if self.brightness_error is not None:
            raise self.brightness_error
        self.brightness = level
        return self.brightness

    def power_action(
        self,
        action: Literal["lock", "sleep", "restart", "shutdown"],
        delay_seconds: int = 0,
    ) -> str:
        self.power_calls.append((action, delay_seconds))
        return f"Executed {action} (delay={delay_seconds}s)"


async def test_get_system_status_with_and_without_battery() -> None:
    laptop_tool = GetSystemStatusTool(backend=_FakeSystemBackend(has_battery=True))
    res1 = await laptop_tool.execute(EmptyArgs())
    assert res1.success is True
    assert res1.data["battery"]["percent"] == 65

    desktop_tool = GetSystemStatusTool(backend=_FakeSystemBackend(has_battery=False))
    res2 = await desktop_tool.execute(EmptyArgs())
    assert res2.success is True
    assert res2.data["battery"] == {"has_battery": False, "power_source": "AC"}


async def test_audio_volume_get_set_change_clamping_and_mute() -> None:
    backend = _FakeSystemBackend()
    tool = AudioVolumeTool(backend=backend)
    assert tool.risk_tier == RiskTier.SAFE

    r_get = await tool.execute(AudioVolumeArgs(action="get"))
    assert r_get.data == {"volume_percent": 50, "muted": False}

    r_set = await tool.execute(AudioVolumeArgs(action="set", level=30))
    assert r_set.data["volume_percent"] == 30

    r_up = await tool.execute(AudioVolumeArgs(action="change", delta=95))
    assert r_up.data["volume_percent"] == 100  # clamped cleanly

    await tool.execute(AudioVolumeArgs(action="set", level=30))
    r_down = await tool.execute(AudioVolumeArgs(action="change", delta=-80))
    assert r_down.data["volume_percent"] == 0

    r_mute = await tool.execute(AudioVolumeArgs(action="mute"))
    assert r_mute.data["muted"] is True

    r_unmute = await tool.execute(AudioVolumeArgs(action="unmute"))
    assert r_unmute.data["muted"] is False

    r_missing = await tool.execute(AudioVolumeArgs(action="set"))
    assert r_missing.success is False


async def test_screen_brightness_and_error_handling() -> None:
    backend = _FakeSystemBackend()
    tool = ScreenBrightnessTool(backend=backend)
    assert (await tool.execute(ScreenBrightnessArgs(action="get"))).data["brightness_percent"] == 70
    assert (await tool.execute(ScreenBrightnessArgs(action="change", delta=-25))).data[
        "brightness_percent"
    ] == 45

    backend.brightness_error = RuntimeError("DDC/CI unsupported")
    err_res = await tool.execute(ScreenBrightnessArgs(action="set", level=50))
    assert err_res.success is False
    assert "unavailable" in (err_res.error or "").lower()


async def test_power_control_tier_and_execution() -> None:
    backend = _FakeSystemBackend()
    tool = PowerControlTool(backend=backend)
    assert tool.risk_tier == RiskTier.CONFIRM

    for action in ("lock", "sleep", "restart", "shutdown"):
        res = await tool.execute(PowerControlArgs(action=action, delay_seconds=5))
        assert res.success is True
        assert res.data["action"] == action

    assert backend.power_calls == [
        ("lock", 5),
        ("sleep", 5),
        ("restart", 5),
        ("shutdown", 5),
    ]
