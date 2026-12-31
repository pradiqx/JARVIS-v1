"""Desktop onboarding preflight checks, Windows shortcut installer, and HKCU autostart manager."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

import httpx
from PIL import Image, ImageDraw

from jarvis.audio import list_audio_devices
from jarvis.config.settings import (
    JarvisSettings,
    describe_gemini_key_source,
    resolve_powershell_executable,
    save_user_settings,
)

_RUN_REG_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_VALUE_NAME = "JARVIS"


@dataclass(frozen=True)
class OnboardingCheckItem:
    """Single readiness indicator surfaced in OnboardingWizard and CLI diagnostics."""

    id: str
    title: str
    status: Literal["ok", "warn", "missing"]
    detail: str
    action_hint: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "detail": self.detail,
            "actionHint": self.action_hint,
        }


@dataclass(frozen=True)
class ShortcutInstallResult:
    """Outcome of Windows Desktop & Start Menu .lnk creation."""

    desktop_path: Path | None
    start_menu_path: Path | None
    icon_path: Path
    target_executable: Path
    message: str


class AutostartRegistryBackend(Protocol):
    """Injectable HKCU Run registry operations for safe hermetic testing."""

    def get_run_command(self, name: str) -> str | None: ...

    def set_run_command(self, name: str, command: str) -> None: ...

    def delete_run_command(self, name: str) -> bool: ...


class WindowsRegistryAutostartBackend:
    """Manages HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run without elevation."""

    def get_run_command(self, name: str) -> str | None:
        if os.name != "nt":
            return None
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, _RUN_REG_SUBKEY, 0, winreg.KEY_READ
            ) as key:
                val, _kind = winreg.QueryValueEx(key, name)
                return str(val)
        except OSError:
            return None

    def set_run_command(self, name: str, command: str) -> None:
        if os.name != "nt":
            raise RuntimeError("Windows Registry autostart is only supported on Windows.")
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, _RUN_REG_SUBKEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete_run_command(self, name: str) -> bool:
        if os.name != "nt":
            return False
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, _RUN_REG_SUBKEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, name)
                return True
        except FileNotFoundError:
            return False


def ensure_orb_icon(icon_path: Path) -> Path:
    """Render a multi-size Arc-Reactor .ico using Pillow (zero Qt display dependency)."""
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    size = 128
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark obsidian disc
    draw.ellipse((6, 6, size - 6, size - 6), fill=(8, 12, 20, 255))
    # Outer Arc-Reactor cyan ring
    draw.ellipse((14, 14, size - 14, size - 14), outline=(0, 229, 255, 255), width=8)
    # Inner accent ring
    draw.ellipse((32, 32, size - 32, size - 32), outline=(0, 184, 212, 220), width=4)
    # Glowing core
    draw.ellipse((48, 48, size - 48, size - 48), fill=(0, 229, 255, 235))

    tmp_path = icon_path.with_name(f".{icon_path.name}.tmp.ico")
    img.save(tmp_path, format="ICO", sizes=[(16, 16), (32, 32), (64, 64)])
    tmp_path.replace(icon_path)
    return icon_path


def _default_ps_runner(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(  # noqa: S603 - resolved PowerShell binary with shell=False
        cmd, capture_output=True, text=True, timeout=20, check=False, shell=False
    )
    combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return (int(proc.returncode), combined.strip())


def _default_ollama_probe(base_url: str) -> bool:
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=1.2)
        return resp.status_code == 200
    except Exception:
        return False


def _default_audio_probe() -> tuple[int, int]:
    devices = list_audio_devices()
    in_count = sum(1 for d in devices if d.max_input_channels > 0)
    out_count = sum(1 for d in devices if d.max_output_channels > 0)
    return (in_count, out_count)


def _ps_single_quoted(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


class DesktopOnboardingService:
    """Preflight readiness diagnostics and WinError-4551-safe Windows launcher controls."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        command_runner: Callable[[list[str]], tuple[int, str]] | None = None,
        registry_backend: AutostartRegistryBackend | None = None,
        ollama_probe: Callable[[str], bool] | None = None,
        audio_probe: Callable[[], tuple[int, int]] | None = None,
        desktop_dir: Path | None = None,
        start_menu_dir: Path | None = None,
    ) -> None:
        self._settings = settings
        self._run_cmd = command_runner or _default_ps_runner
        self._registry = registry_backend or WindowsRegistryAutostartBackend()
        self._ollama_probe = ollama_probe or _default_ollama_probe
        self._audio_probe = audio_probe or _default_audio_probe
        self._desktop_dir = desktop_dir
        self._start_menu_dir = start_menu_dir

    def resolve_pythonw_executable(self) -> Path:
        """Prefer windowless pythonw.exe alongside current Python interpreter."""
        py_exe = Path(sys.executable)
        pw = py_exe.with_name("pythonw.exe")
        return pw if pw.exists() else py_exe

    def resolve_desktop_shortcut_path(self) -> Path:
        base = self._desktop_dir or (Path.home() / "Desktop")
        return base / "JARVIS.lnk"

    def resolve_start_menu_shortcut_path(self) -> Path:
        if self._start_menu_dir is not None:
            return self._start_menu_dir / "JARVIS.lnk"
        appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "JARVIS.lnk"

    def is_autostart_enabled(self) -> bool:
        """Return True when HKCU Run entry is registered."""
        return bool(self._registry.get_run_command(_RUN_VALUE_NAME))

    def collect_preflight_checks(self) -> list[OnboardingCheckItem]:
        """Run crisp non-destructive readiness checks across core JARVIS subsystems."""
        checks: list[OnboardingCheckItem] = []

        # 1. Python runtime
        ver = sys.version_info
        py_ok = ver >= (3, 11)
        checks.append(
            OnboardingCheckItem(
                id="python",
                title="Python Runtime",
                status="ok" if py_ok else "warn",
                detail=f"Python {ver.major}.{ver.minor}.{ver.micro} (.venv)",
                action_hint="" if py_ok else "Upgrade to Python 3.11+.",
            )
        )

        # 2. Gemini API key (.env or Windows DPAPI)
        src, has_conflict = describe_gemini_key_source(
            env_file=self._settings.env_file_path,
            dpapi_path=self._settings.secrets_dpapi_path,
        )
        if self._settings.has_gemini_api_key or src != "missing":
            detail = f"Configured via {src}" + (" (overrides OS env)" if has_conflict else "")
            checks.append(
                OnboardingCheckItem(
                    id="gemini_key",
                    title="Gemini Live API Key",
                    status="ok",
                    detail=detail,
                )
            )
        else:
            checks.append(
                OnboardingCheckItem(
                    id="gemini_key",
                    title="Gemini Live API Key",
                    status="missing",
                    detail="No GEMINI_API_KEY found in .env or DPAPI.",
                    action_hint="Paste your key in Step 2 (stored DPAPI-encrypted).",
                )
            )

        # 3. Audio devices
        try:
            in_cnt, out_cnt = self._audio_probe()
            if in_cnt > 0 and out_cnt > 0:
                checks.append(
                    OnboardingCheckItem(
                        id="audio",
                        title="Microphone & Speaker",
                        status="ok",
                        detail=f"{in_cnt} mic input(s), {out_cnt} output(s) ready",
                    )
                )
            else:
                checks.append(
                    OnboardingCheckItem(
                        id="audio",
                        title="Microphone & Speaker",
                        status="warn",
                        detail=f"Inputs={in_cnt}, Outputs={out_cnt} (text mode still works)",
                        action_hint="Connect mic/speaker or select devices in Settings.",
                    )
                )
        except Exception as exc:
            checks.append(
                OnboardingCheckItem(
                    id="audio",
                    title="Microphone & Speaker",
                    status="warn",
                    detail=f"Audio probe warning: {exc}",
                )
            )

        # 4. Offline Ollama fallback
        ollama_up = self._ollama_probe(self._settings.offline.ollama_base_url)
        ollama_bin = shutil.which("ollama")
        if ollama_up:
            checks.append(
                OnboardingCheckItem(
                    id="ollama",
                    title="Offline LLM (Ollama)",
                    status="ok",
                    detail=f"Reachable ({self._settings.offline.ollama_model})",
                )
            )
        else:
            checks.append(
                OnboardingCheckItem(
                    id="ollama",
                    title="Offline LLM (Ollama)",
                    status="warn",
                    detail="Server offline" if ollama_bin else "Ollama service not reachable",
                    action_hint="Start 'ollama serve' if offline fallback is needed.",
                )
            )

        # 5. PathGuard & Windows Launcher
        desk_exists = self.resolve_desktop_shortcut_path().exists()
        sm_exists = self.resolve_start_menu_shortcut_path().exists()
        autostart_on = self.is_autostart_enabled()
        checks.append(
            OnboardingCheckItem(
                id="shortcuts",
                title="Windows Shortcuts & Autostart",
                status="ok" if (desk_exists or sm_exists) else "warn",
                detail=(
                    f"Desktop={'Yes' if desk_exists else 'No'}, "
                    f"StartMenu={'Yes' if sm_exists else 'No'}, "
                    f"Autostart={'On' if autostart_on else 'Off'} (pythonw.exe Safe)"
                ),
                action_hint="Optional: create WinError-4551-safe .lnk shortcuts in Step 4.",
            )
        )
        return checks

    def install_shortcuts(
        self,
        *,
        desktop: bool = True,
        start_menu: bool = True,
        start_sleeping: bool = False,
        launch_mode: str | None = None,
    ) -> ShortcutInstallResult:
        """Create Windows .lnk shortcuts pointing to pythonw.exe -m jarvis.main --app|--gui."""
        icon_path = ensure_orb_icon(self._settings.data_path / "jarvis_orb.ico")
        target_exe = self.resolve_pythonw_executable()
        work_dir = self._settings.jarvis_home
        mode = (launch_mode or self._settings.onboarding.launch_mode or "app").strip().lower()
        mode_flag = "--gui" if mode == "gui" else "--app"
        gui_args = f"-m jarvis.main {mode_flag}" + (" --start-sleeping" if start_sleeping else "")

        targets: list[tuple[str, Path]] = []
        if desktop:
            targets.append(("desktop", self.resolve_desktop_shortcut_path()))
        if start_menu:
            targets.append(("start_menu", self.resolve_start_menu_shortcut_path()))

        if not targets:
            return ShortcutInstallResult(
                desktop_path=None,
                start_menu_path=None,
                icon_path=icon_path,
                target_executable=target_exe,
                message="No shortcut target selected.",
            )

        ps_lines = ["$ws = New-Object -ComObject WScript.Shell"]
        desk_out: Path | None = None
        sm_out: Path | None = None
        for kind, lnk_path in targets:
            lnk_path.parent.mkdir(parents=True, exist_ok=True)
            if kind == "desktop":
                desk_out = lnk_path
            else:
                sm_out = lnk_path
            ps_lines.extend(
                [
                    f"$sc = $ws.CreateShortcut({_ps_single_quoted(str(lnk_path))})",
                    f"$sc.TargetPath = {_ps_single_quoted(str(target_exe))}",
                    f"$sc.Arguments = {_ps_single_quoted(gui_args)}",
                    f"$sc.WorkingDirectory = {_ps_single_quoted(str(work_dir))}",
                    f"$sc.IconLocation = {_ps_single_quoted(f'{icon_path},0')}",
                    "$sc.Description = 'JARVIS Voice & Desktop Assistant'",
                    "$sc.Save()",
                ]
            )

        shell_exe = resolve_powershell_executable(prefer_pwsh=True)
        code, output = self._run_cmd(
            [shell_exe, "-NoProfile", "-NonInteractive", "-Command", "; ".join(ps_lines)]
        )
        if code != 0:
            raise RuntimeError(f"Shortcut creation failed (exit {code}): {output}")

        self._settings.onboarding.desktop_shortcut_created = bool(desktop)
        save_user_settings(self._settings)

        created_labels = [kind for kind, _ in targets]
        return ShortcutInstallResult(
            desktop_path=desk_out,
            start_menu_path=sm_out,
            icon_path=icon_path,
            target_executable=target_exe,
            message=f"Created {' & '.join(created_labels)} pythonw.exe shortcut(s).",
        )

    def set_autostart(self, enabled: bool, *, launch_mode: str | None = None) -> bool:
        """Toggle HKCU Run autostart invoking pythonw.exe (--app or --gui) --start-sleeping."""
        if enabled:
            pyw = self.resolve_pythonw_executable()
            mode = (launch_mode or self._settings.onboarding.launch_mode or "app").strip().lower()
            mode_flag = "--gui" if mode == "gui" else "--app"
            cmd = f'"{pyw}" -m jarvis.main {mode_flag} --start-sleeping'
            self._registry.set_run_command(_RUN_VALUE_NAME, cmd)
        else:
            self._registry.delete_run_command(_RUN_VALUE_NAME)
        self._settings.onboarding.autostart_enabled = bool(enabled)
        save_user_settings(self._settings)
        return self._settings.onboarding.autostart_enabled

    def mark_completed(self, completed: bool = True) -> Path:
        """Persist onboarding completion flag cleanly into data/user_settings.yaml."""
        self._settings.onboarding.completed = bool(completed)
        return save_user_settings(self._settings)


__all__ = [
    "AutostartRegistryBackend",
    "DesktopOnboardingService",
    "OnboardingCheckItem",
    "ShortcutInstallResult",
    "WindowsRegistryAutostartBackend",
    "ensure_orb_icon",
]
