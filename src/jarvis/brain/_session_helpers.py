"""Standalone runtime helpers extracted from SessionManager."""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
import sys

from google.genai import types

from jarvis.config.settings import resolve_powershell_executable
from jarvis.tools.builtin import EnterSleepModeTool


def _default_windows_toast(title: str, message: str) -> None:
    """Best-effort non-blocking Windows desktop toast notification."""
    if sys.platform != "win32":
        return
    safe_title = title.replace("'", "''")
    safe_msg = message.replace("'", "''")
    ps_script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] > $null; "
        "$tpl = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
        "$nodes = $tpl.GetElementsByTagName('text'); "
        f"$nodes.Item(0).AppendChild($tpl.CreateTextNode('{safe_title}')) > $null; "
        f"$nodes.Item(1).AppendChild($tpl.CreateTextNode('{safe_msg}')) > $null; "
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($tpl); "
        "$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'JARVIS'); "
        "$notifier.Show($toast);"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with contextlib.suppress(Exception):
        subprocess.run(  # noqa: S603 - resolved PowerShell executable with shell=False
            [
                resolve_powershell_executable(),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps_script,
            ],
            check=False,
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
            creationflags=creationflags,
        )


def build_enter_sleep_tool() -> types.Tool:
    """Return a standalone Gemini Tool wrapping EnterSleepModeTool."""
    decl = EnterSleepModeTool(on_sleep_requested=lambda _r: None).to_gemini_declaration()
    return types.Tool(function_declarations=[decl])


def _is_network_or_auth_outage(exc: Exception) -> bool:
    if isinstance(exc, (OSError, TimeoutError, ConnectionError)):
        return True
    err_lower = str(exc).lower()
    markers = (
        "gemini_api_key is missing",
        "api key not valid",
        "network",
        "getaddrinfo",
        "name resolution",
        "dns",
        "unreachable",
        "connection refused",
        "connection reset",
        "timed out",
        "connect failed",
        "cannot connect",
        "clientconnectorerror",
    )
    return any(marker in err_lower for marker in markers)


async def _default_cloud_probe() -> bool:
    try:
        async with asyncio.timeout(2.5):
            _reader, writer = await asyncio.open_connection(
                "generativelanguage.googleapis.com", 443
            )
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        return True
    except Exception:
        return False
