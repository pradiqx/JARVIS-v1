"""Unit tests for Inch 20 Desktop Onboarding diagnostics, icon/shortcut & autostart packaging."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.config import load_settings
from jarvis.onboarding import DesktopOnboardingService, ensure_orb_icon


class _FakeRegistry:
    """In-memory HKCU Run mock so tests never touch Windows Registry."""

    def __init__(self) -> None:
        self.entries: dict[str, str] = {}

    def get_run_command(self, name: str) -> str | None:
        return self.entries.get(name)

    def set_run_command(self, name: str, command: str) -> None:
        self.entries[name] = command

    def delete_run_command(self, name: str) -> bool:
        return self.entries.pop(name, None) is not None


def test_ensure_orb_icon_writes_valid_ico(tmp_path: Path) -> None:
    ico = ensure_orb_icon(tmp_path / "jarvis_orb.ico")
    raw = ico.read_bytes()
    assert ico.exists()
    # ICO header magic bytes: reserved(2)=0, type(2)=1
    assert raw[:4] == b"\x00\x00\x01\x00"


def test_onboarding_preflight_checks_shortcuts_and_autostart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=AIzaUnitTest12345\n", encoding="utf-8")
    settings = load_settings(env_file=env_file, anchor_caches=False)

    fake_reg = _FakeRegistry()
    invoked_cmds: list[list[str]] = []
    fake_desktop = tmp_path / "Desktop"
    fake_start = tmp_path / "StartMenu"

    def _fake_runner(cmd: list[str]) -> tuple[int, str]:
        invoked_cmds.append(cmd)
        # Simulate PowerShell creating the .lnk files requested
        fake_desktop.mkdir(parents=True, exist_ok=True)
        fake_start.mkdir(parents=True, exist_ok=True)
        (fake_desktop / "JARVIS.lnk").write_bytes(b"lnk")
        (fake_start / "JARVIS.lnk").write_bytes(b"lnk")
        return (0, "ok")

    svc = DesktopOnboardingService(
        settings,
        command_runner=_fake_runner,
        registry_backend=fake_reg,
        ollama_probe=lambda _url: True,
        audio_probe=lambda: (2, 1),
        desktop_dir=fake_desktop,
        start_menu_dir=fake_start,
    )

    checks = {c.id: c for c in svc.collect_preflight_checks()}
    assert checks["python"].status == "ok"
    assert checks["gemini_key"].status == "ok"
    assert checks["audio"].status == "ok"
    assert checks["ollama"].status == "ok"
    assert checks["shortcuts"].status == "warn"

    res = svc.install_shortcuts(desktop=True, start_menu=True)
    assert res.desktop_path == fake_desktop / "JARVIS.lnk"
    assert res.start_menu_path == fake_start / "JARVIS.lnk"
    assert res.icon_path.exists()
    assert len(invoked_cmds) == 1
    assert "WScript.Shell" in invoked_cmds[0][-1]
    assert "-m jarvis.main --app" in invoked_cmds[0][-1]

    res_gui = svc.install_shortcuts(desktop=True, start_menu=False, launch_mode="gui")
    assert res_gui.desktop_path == fake_desktop / "JARVIS.lnk"
    assert "-m jarvis.main --gui" in invoked_cmds[1][-1]

    assert svc.set_autostart(True) is True
    assert "JARVIS" in fake_reg.entries
    assert "--app --start-sleeping" in fake_reg.entries["JARVIS"]

    after_checks = {c.id: c for c in svc.collect_preflight_checks()}
    assert after_checks["shortcuts"].status == "ok"

    assert svc.set_autostart(False) is False
    assert "JARVIS" not in fake_reg.entries

    saved_yaml = svc.mark_completed(True)
    assert saved_yaml.exists()

    reloaded = load_settings(env_file=env_file, anchor_caches=False)
    assert reloaded.onboarding.completed is True
    assert reloaded.onboarding.desktop_shortcut_created is True
    assert reloaded.onboarding.autostart_enabled is False
    assert reloaded.onboarding.launch_mode == "app"


def test_packaging_scripts_and_spec_exist() -> None:
    root = Path(__file__).resolve().parents[2]
    ps_install = (root / "scripts" / "install_desktop_shortcut.ps1").read_text(encoding="utf-8")
    ps_boot = (root / "scripts" / "bootstrap_windows.ps1").read_text(encoding="utf-8")
    iss_text = (root / "scripts" / "installer.iss").read_text(encoding="utf-8")
    spec_text = (root / "scripts" / "jarvis.spec").read_text(encoding="utf-8")
    assert "pythonw.exe" in ps_install
    assert '$Mode = "app"' in ps_install
    assert "-m jarvis.main --$Mode" in ps_install
    assert "uv" in ps_boot and "install_desktop_shortcut.ps1" in ps_boot
    assert "pythonw.exe" in iss_text and "--app" in iss_text
    assert "WinError 4551" in spec_text
    assert "jarvis/web/static" in spec_text
    assert "jarvis.web" in spec_text and "jarvis.tray" in spec_text
    assert "jarvis.rag" in spec_text and "jarvis.onboarding" in spec_text
