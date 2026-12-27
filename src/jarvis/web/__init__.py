"""Embedded Localhost Web Control Center for JARVIS v1."""

from jarvis.web.auth import WebAuthManager, is_allowed_origin, is_loopback_host
from jarvis.web.launcher import launch_control_panel_window
from jarvis.web.server import STATIC_DIR, WebControlServer

__all__ = [
    "STATIC_DIR",
    "WebAuthManager",
    "WebControlServer",
    "is_allowed_origin",
    "is_loopback_host",
    "launch_control_panel_window",
]
