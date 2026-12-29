"""Frameless Edge/Chrome --app launcher with safe browser fallback."""

from __future__ import annotations

import subprocess
import webbrowser
from collections.abc import Callable
from typing import Literal

from jarvis.config.logging_setup import get_logger
from jarvis.tools.builtin.browser_cdp import find_chromium_executable

logger = get_logger("jarvis.web.launcher")

ProcessSpawner = Callable[[list[str]], object]
WebBrowserOpener = Callable[[str], bool]


def _default_spawn(cmd: list[str]) -> subprocess.Popen[bytes]:
    creationflags = 0
    if hasattr(subprocess, "DETACHED_PROCESS"):
        creationflags = int(subprocess.DETACHED_PROCESS) | int(subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(  # noqa: S603 - discovered Chromium binary + --app URL
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )


def launch_control_panel_window(
    url: str,
    *,
    preferred_browser: Literal["auto", "edge", "chrome"] = "auto",
    spawner: ProcessSpawner | None = None,
    browser_opener: WebBrowserOpener | None = None,
) -> str:
    """Open JARVIS Control Center in frameless --app desktop window, or default browser."""
    clean_url = url.strip()
    if not clean_url:
        raise ValueError("Control Panel URL is empty.")

    exe = find_chromium_executable(preferred_browser)
    spawn = spawner or _default_spawn
    if exe is not None:
        try:
            spawn([str(exe), f"--app={clean_url}"])
            logger.info("control_panel_launched_app", executable=str(exe))
            return f"Opened JARVIS Control Center window via {exe.name}."
        except Exception as exc:
            logger.warning("control_panel_app_launch_fallback", error=str(exc))

    opener = browser_opener or webbrowser.open
    opened = opener(clean_url)
    logger.info("control_panel_launched_browser", opened=opened)
    return "Opened JARVIS Control Center in default browser."


__all__ = ["launch_control_panel_window"]
